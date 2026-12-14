// SPDX-License-Identifier: GPL-2.0
/*
 * dmcset: set the PX30/RK3326 DRAM rate through the Rockchip SiP SMC
 * interface (same calls as drivers/devfreq/px30_dmc.c), from a module.
 *
 *   insmod dmcset.ko                 read the rate only
 *   insmod dmcset.ko rate_mhz=528    ask for 528 MHz
 *   insmod dmcset.ko timing=0 ...    leave the firmware's settings page all zero
 *
 * timing=1 (default) writes the board's DRAM settings (ddr_timing_y3506.h) into
 * the second share page before DRAM_INIT, as the vendor driver does. With a zero
 * page the firmware uses its built-in defaults (memory termination off up to 666 MHz).
 */
#include <linux/arm-smccc.h>
#include <linux/completion.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/irq.h>
#include <linux/irqdomain.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/of_irq.h>
#include <linux/pm_qos.h>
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
MODULE_PARM_DESC(rate_mhz, "DRAM rate to set in MHz (0 = read only)");

static int busy_wait_ms = 85;
module_param(busy_wait_ms, int, 0444);
MODULE_PARM_DESC(busy_wait_ms, "wait for the done interrupt, in ms");

static int timing = 1;
module_param(timing, int, 0444);
MODULE_PARM_DESC(timing, "1 = give the firmware the board's DRAM settings, 0 = zero page");

static struct dmc_page __iomem *page;
static int dmc_irq;
static DECLARE_COMPLETION(dmc_done);
static bool irq_ok;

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

static int dmcset_set(void)
{
	struct pm_qos_request q;
	struct arm_smccc_res res;
	unsigned long asked = (unsigned long)rate_mhz * 1000000UL, rounded, before, after;
	bool timeout = false;
	int ret = 0;

	before = get_rate();
	pr_info("dmcset: cpu_latency_qos_add_request\n");
	cpu_latency_qos_add_request(&q, 0);
	pr_info("dmcset: rockchip_pmu_block\n");
	ret = rockchip_pmu_block();
	if (ret) {
		pr_err("dmcset: rockchip_pmu_block failed %d\n", ret);
		goto out_qos;
	}

	pr_info("dmcset: ROUND_RATE %lu\n", asked);
	writel(asked, &page->hz);
	res = sip(PAGE_TYPE_DDR, CMD_ROUND_RATE);
	pr_info("dmcset: ROUND_RATE a0=%ld a1=%ld\n", (long)(int)res.a0, (long)res.a1);
	if (res.a0 != 0 || res.a1 == 0) {
		ret = -EINVAL;
		goto out_unblock;
	}
	rounded = res.a1;
	writel(rounded, &page->hz);
	reinit_completion(&dmc_done);

	pr_info("dmcset: SET_RATE %lu\n", rounded);
	res = sip(PAGE_TYPE_DDR, CMD_SET_RATE);
	pr_info("dmcset: SET_RATE returned a0=%ld a1=%ld\n", (long)(int)res.a0, (long)(int)res.a1);
	if ((int)res.a1 == -6) {
		pr_info("dmcset: pending, waiting %d ms\n", busy_wait_ms);
		if (!wait_for_completion_timeout(&dmc_done, msecs_to_jiffies(busy_wait_ms))) {
			timeout = true;
			pr_warn("dmcset: wait for done irq TIMED OUT\n");
		}
	}

out_unblock:
	pr_info("dmcset: rockchip_pmu_unblock\n");
	rockchip_pmu_unblock();
out_qos:
	cpu_latency_qos_remove_request(&q);
	after = get_rate();
	pr_info("dmcset: asked %lu Hz, rounded %lu Hz, now %lu Hz (before %lu), set a0=%ld a1=%ld%s\n",
		asked, ret ? 0UL : rounded, after, before,
		(long)(int)res.a0, (long)(int)res.a1, timeout ? " TIMEOUT" : "");
	return ret;
}

/* Must run before DRAM_INIT: the firmware reads the settings there. */
static void dmcset_timing(void)
{
	void __iomem *t = (void __iomem *)page + TIMING_OFFSET;
	int i;

	if (timing)
		for (i = 0; i < ARRAY_SIZE(ddr_timing_y3506); i++)
			writel(ddr_timing_y3506[i], t + 4 * i);
	pr_info("dmcset: timing=%d (%s), word22=%u word23=%u word164=%u\n", timing,
		timing ? "board settings written" : "zero page",
		readl(t + 4 * 22), readl(t + 4 * 23), readl(t + 4 * 164));
}

static int __init dmcset_init(void)
{
	struct device_node *np;
	struct arm_smccc_res res;
	phys_addr_t pa;
	int ret;

	pr_info("dmcset: GET_VERSION\n");
	res = sip(0, CMD_GET_VERSION);
	pr_info("dmcset: version a0=0x%lx a1=0x%lx\n", res.a0, res.a1);
	if (res.a0 != 0 || res.a1 < 0x103)
		return -ENODEV;

	pr_info("dmcset: SHARE_MEM\n");
	arm_smccc_smc(PX30_SIP_SHARE_MEM, 2, PAGE_TYPE_DDR, 0, 0, 0, 0, 0, &res);
	pr_info("dmcset: share mem a0=0x%lx a1=0x%lx\n", res.a0, res.a1);
	if (res.a0 != 0 || res.a1 == 0)
		return -ENODEV;
	pa = res.a1;
	page = ioremap(pa, 2 * 4096);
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
	ret = request_irq(dmc_irq, dmcset_irq, 0, "dmcset", &dmc_done);
	if (ret) {
		pr_err("dmcset: request_irq %d failed %d\n", dmc_irq, ret);
		goto err_unmap;
	}
	irq_ok = true;
	writel(irqd_to_hwirq(irq_get_irq_data(dmc_irq)), &page->complt_hwirq);
	pr_info("dmcset: irq %d hwirq %lu\n", dmc_irq, irqd_to_hwirq(irq_get_irq_data(dmc_irq)));

	dmcset_timing();

	pr_info("dmcset: DRAM_INIT\n");
	res = sip(PAGE_TYPE_DDR, CMD_DRAM_INIT);
	pr_info("dmcset: DRAM_INIT a0=%ld a1=%ld\n", (long)(int)res.a0, (long)(int)res.a1);
	pr_info("dmcset: rate now %lu Hz\n", get_rate());

	if (rate_mhz > 0) {
		ret = dmcset_set();
		if (ret)
			pr_err("dmcset: set failed %d (module stays loaded)\n", ret);
	}
	return 0;

err_unmap:
	iounmap(page);
	page = NULL;
	return ret;
}

static void __exit dmcset_exit(void)
{
	if (irq_ok)
		free_irq(dmc_irq, &dmc_done);
	if (page)
		iounmap(page);
}

module_init(dmcset_init);
module_exit(dmcset_exit);
MODULE_DESCRIPTION("Set PX30/RK3326 DRAM rate via Rockchip SiP SMC");
MODULE_LICENSE("GPL");
