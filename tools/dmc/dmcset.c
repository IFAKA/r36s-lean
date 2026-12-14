// SPDX-License-Identifier: GPL-2.0
/*
 * dmcset: raise the PX30/RK3326 DRAM clock once per boot through the Rockchip SiP SMC
 * interface, in the order of the vendor driver (rockchip-linux 4.4, rockchip_dmc.c).
 *
 *   insmod dmcset.ko rate_mhz=450      450, 528 or 666
 *
 * DRAM_INIT runs once, at the boot clock. The module cannot be removed, so it cannot
 * run a second time and there is no switch back: a reboot restores the boot clock.
 * It refuses when the clock is not the boot clock or the cpufreq governor is not
 * "performance". vdd_logic is raised to the rate's voltage first and held there.
 * The board's DRAM settings (ddr_timing_y3506.h) go into the second share page.
 */
#include <linux/arm-smccc.h>
#include <linux/completion.h>
#include <linux/cpu.h>
#include <linux/cpufreq.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/irq.h>
#include <linux/irqdomain.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/of_irq.h>
#include <linux/pm_qos.h>
#include <linux/regulator/consumer.h>
#include <soc/rockchip/pm_domains.h>

#include "ddr_timing_y3506.h"

#define SIP_DRAM_FREQ		0x82000008
#define PX30_SIP_SHARE_MEM	0x82000009
#define PAGE_TYPE_DDR		2
#define TIMING_OFFSET		4096

#define CMD_DRAM_INIT		0x00
#define CMD_SET_RATE		0x01
#define CMD_ROUND_RATE		0x02
#define CMD_GET_RATE		0x05
#define CMD_GET_VERSION		0x08

#define SCREEN_MIPI		7	/* vendor dt-bindings/display/rk_fb.h; this panel is DSI */
#define BOOT_HZ_MIN		320000000UL
#define BOOT_HZ_MAX		340000000UL

struct dmc_page {
	u32 hz;
	u32 lcdc_type;
	u32 vop;
	u32 vop_dclk_mode;
	u32 sr_idle_en;
	u32 addr_mcu_el3;
	u32 wait_flag1;
	u32 wait_flag0;
	u32 complt_hwirq;
};

static int rate_mhz;
module_param(rate_mhz, int, 0444);
MODULE_PARM_DESC(rate_mhz, "DRAM rate to set in MHz: 450, 528 or 666");

/* vdd_logic per rate: the OPP table of the console's device tree (opp-table-dmc) */
static const struct { int mhz, uv; } opps[] = {
	{ 450, 950000 }, { 528, 975000 }, { 666, 1050000 },
};

static struct dmc_page __iomem *page;
static int dmc_irq;
static DECLARE_COMPLETION(dmc_done);
static struct regulator *vdd_logic;	/* held while loaded: keeps the minimum voltage */

static irqreturn_t dmcset_irq(int irq, void *data)
{
	complete(&dmc_done);
	return IRQ_HANDLED;
}

static struct arm_smccc_res sip(unsigned long arg0, unsigned long cmd)
{
	struct arm_smccc_res res;

	arm_smccc_smc(SIP_DRAM_FREQ, arg0, 0, cmd, 0, 0, 0, 0, &res);
	return res;
}

static unsigned long get_rate(void)
{
	struct arm_smccc_res res = sip(PAGE_TYPE_DDR, CMD_GET_RATE);

	return (int)res.a0 ? 0 : res.a1;
}

static void dmcset_set(int uv)
{
	struct pm_qos_request q;
	struct arm_smccc_res res;
	unsigned long asked = (unsigned long)rate_mhz * 1000000UL, before, after;
	bool timeout = false;
	int ret;

	before = get_rate();
	writel(asked, &page->hz);
	res = sip(PAGE_TYPE_DDR, CMD_ROUND_RATE);
	pr_info("dmcset: ROUND_RATE %lu a0=%ld a1=%ld\n", asked, (long)(int)res.a0, (long)res.a1);
	if (res.a0 != 0 || res.a1 != asked) {
		pr_err("dmcset: firmware does not offer %lu Hz, no switch\n", asked);
		return;
	}

	/* up: voltage first */
	ret = regulator_set_voltage(vdd_logic, uv, INT_MAX);
	if (ret || regulator_get_voltage(vdd_logic) < uv) {
		pr_err("dmcset: vdd_logic %d uV not reached (set %d, now %d), no switch\n",
		       uv, ret, regulator_get_voltage(vdd_logic));
		return;
	}
	pr_info("dmcset: vdd_logic %d uV\n", regulator_get_voltage(vdd_logic));

	cpu_latency_qos_add_request(&q, 0);
	cpus_read_lock();	/* no CPU hotplug during the switch */
	ret = rockchip_pmu_block();
	if (ret) {
		pr_err("dmcset: rockchip_pmu_block failed %d, no switch\n", ret);
		goto out;
	}

	writel(asked, &page->hz);
	/* as the vendor clk driver: the firmware switches in the screen's blank time */
	writel(SCREEN_MIPI, &page->lcdc_type);
	writel(1, &page->wait_flag1);
	writel(1, &page->wait_flag0);
	reinit_completion(&dmc_done);

	pr_info("dmcset: SET_RATE %lu\n", asked);
	res = sip(PAGE_TYPE_DDR, CMD_SET_RATE);
	if ((int)res.a1 == -6 &&
	    !wait_for_completion_timeout(&dmc_done, msecs_to_jiffies(85)))
		timeout = true;
	rockchip_pmu_unblock();
out:
	cpus_read_unlock();
	cpu_latency_qos_remove_request(&q);
	after = get_rate();
	pr_info("dmcset: asked %lu Hz, rounded %lu Hz, now %lu Hz (before %lu), set a0=%ld a1=%ld%s\n",
		asked, asked, after, before,
		(long)(int)res.a0, (long)(int)res.a1, timeout ? " TIMEOUT" : "");
}

/* A cpufreq change must not run during the switch (the vendor driver locks the policy). */
static bool governor_is_performance(void)
{
	struct cpufreq_policy *policy = cpufreq_cpu_get(0);
	bool ok;

	if (!policy)
		return false;
	ok = policy->governor && !strcmp(policy->governor->name, "performance");
	cpufreq_cpu_put(policy);
	return ok;
}

/* Must run before DRAM_INIT: the firmware reads the settings there. */
static void dmcset_timing(void)
{
	void __iomem *t = (void __iomem *)page + TIMING_OFFSET;
	int i;

	for (i = 0; i < ARRAY_SIZE(ddr_timing_y3506); i++)
		writel(ddr_timing_y3506[i], t + 4 * i);
}

static int __init dmcset_init(void)
{
	struct device_node *np;
	struct arm_smccc_res res;
	unsigned long hz;
	int i, uv = 0, ret;

	for (i = 0; i < ARRAY_SIZE(opps); i++)
		if (opps[i].mhz == rate_mhz)
			uv = opps[i].uv;
	if (!uv) {
		pr_err("dmcset: refused: rate_mhz=%d, give 450, 528 or 666\n", rate_mhz);
		return -EINVAL;
	}

	res = sip(0, CMD_GET_VERSION);
	pr_info("dmcset: version a0=0x%lx a1=0x%lx\n", res.a0, res.a1);
	if (res.a0 != 0 || res.a1 < 0x103)
		return -ENODEV;

	hz = get_rate();
	if (hz < BOOT_HZ_MIN || hz > BOOT_HZ_MAX) {
		pr_err("dmcset: refused: clock is %lu Hz, not the boot clock (already switched?), reboot first\n", hz);
		return -EBUSY;
	}
	if (!governor_is_performance()) {
		pr_err("dmcset: refused: set the cpufreq governor to performance first\n");
		return -EBUSY;
	}

	arm_smccc_smc(PX30_SIP_SHARE_MEM, 2, PAGE_TYPE_DDR, 0, 0, 0, 0, 0, &res);
	pr_info("dmcset: share mem a0=0x%lx a1=0x%lx\n", res.a0, res.a1);
	if (res.a0 != 0 || res.a1 == 0)
		return -ENODEV;
	page = ioremap(res.a1, 2 * 4096);
	if (!page)
		return -ENOMEM;
	memset_io(page, 0, 2 * 4096);

	np = of_find_compatible_node(NULL, NULL, "rockchip,px30-dmc");
	if (!np) {
		ret = -ENODEV;
		goto err_unmap;
	}
	dmc_irq = irq_of_parse_and_map(np, 0);
	of_node_put(np);
	if (dmc_irq <= 0) {
		pr_err("dmcset: no irq in dmc node\n");
		ret = -ENODEV;
		goto err_unmap;
	}
	vdd_logic = regulator_get_optional(NULL, "vdd_logic");
	if (IS_ERR(vdd_logic)) {
		ret = PTR_ERR(vdd_logic);
		pr_err("dmcset: refused: no vdd_logic regulator %d\n", ret);
		goto err_unmap;
	}
	ret = request_irq(dmc_irq, dmcset_irq, 0, "dmcset", &dmc_done);
	if (ret) {
		pr_err("dmcset: request_irq %d failed %d\n", dmc_irq, ret);
		goto err_regulator;
	}
	writel(irqd_to_hwirq(irq_get_irq_data(dmc_irq)), &page->complt_hwirq);
	dmcset_timing();

	/* From here on return 0 whatever happens: a loaded module cannot DRAM_INIT twice. */
	pr_info("dmcset: DRAM_INIT\n");
	res = sip(PAGE_TYPE_DDR, CMD_DRAM_INIT);
	pr_info("dmcset: DRAM_INIT a0=%ld a1=%ld\n", (long)(int)res.a0, (long)(int)res.a1);
	if (res.a0)
		pr_err("dmcset: DRAM_INIT failed, no switch\n");
	else
		dmcset_set(uv);
	return 0;

err_regulator:
	regulator_put(vdd_logic);
err_unmap:
	iounmap(page);
	return ret;
}

/* No module_exit on purpose: rmmod fails, so one DRAM_INIT and one switch per boot. */
module_init(dmcset_init);
MODULE_DESCRIPTION("Raise PX30/RK3326 DRAM rate once via Rockchip SiP SMC");
MODULE_LICENSE("GPL");
