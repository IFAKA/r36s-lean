"""Build the R36S 7.x dtb from the ROCKNIX r36s dtb with our five edits.
usage: python3 -I mkdtb7.py [--otg-phy] [--otg-peripheral] ROCKNIX_R36S.dtb STOCK_4.4.dtb OUT.dtb [OUT_PANEL_TXT]
  --otg-phy: extra edit for the usbdev image only (u2phy_otg okay, see main())
  --otg-peripheral (needs --otg-phy; EXPERIMENT, usbdev2 spare dtb only): usb20_otg dr_mode peripheral and role-switch-default-mode peripheral (see main())
Edits (all in the dts, the place where each board number lives):
 1 bake the stock panel (generic-dsi panel_description) into dsi panel@0 (our u-boot has no 'fdt apply')
 2 delete CPU opp-1416000000 turbo node (cap stays 1296 MHz)
 3 GPU table 400/480/520 MHz (remove 560)
 4 CMA 32 MiB and dmc disabled: verified only (already so in the ROCKNIX dtb)
 5 battery OCV table: ours (stock rk817 ocv_table, mV, 0..100 percent in 5 steps)
 6 aliases mmc0 = sdmmc (TF1, ff370000), mmc1 = sdio (TF2, ff380000). ROCKNIX has them swapped, so the
   system card would be /dev/mmcblk1 and our rootfs fstab (/dev/mmcblk0p2, /dev/mmcblk0p3) and boot args
   would break. Root fix: the numbering comes from the aliases.
 7 panel enable-gpios (gpio1 pin 18) and vcc_lcd 3.3 V always on, as the stock dtb.
 8 console wiring from the stock dtb, mapped by function: joypad buttons, volume keys, stick mux, TF2 card detect,
   blue LED (moved off the stick mux enable pin), pinctrl groups btn_pins / btn_pins_vol. Headphone detect (gpio2 22)
   is already equal. Speaker amp (stock codec spk-ctl-gpios gpio3 20): step 9 adds a simple-audio-amplifier on that pin.
Panel logic is a re-implementation of ROCKNIX importpanel.py (read, not run)."""
import sys, struct, subprocess, re, math

def parse_dtb(b):
    magic, total, off_st, off_str, _, ver, _, _, sz_str, sz_st = struct.unpack('>IIIIIIIIII', b[:40])
    assert magic == 0xd00dfeed
    st = b[off_st:off_st + sz_st]; strs = b[off_str:off_str + sz_str]
    p = 0
    def node():
        nonlocal p
        end = st.index(b'\0', p); name = st[p:end].decode(); p = (end + 4) & ~3
        n = {'name': name, 'props': {}, 'nodes': {}}
        while True:
            tok = struct.unpack('>I', st[p:p + 4])[0]; p += 4
            if tok == 1:
                c = node(); n['nodes'][c['name']] = c
            elif tok == 3:
                ln, no = struct.unpack('>II', st[p:p + 8]); p += 8
                nm = strs[no:strs.index(b'\0', no)].decode()
                n['props'][nm] = st[p:p + ln]; p = (p + ln + 3) & ~3
            elif tok == 2:
                return n
            elif tok == 4:
                continue
            else:
                raise ValueError(tok)
    assert struct.unpack('>I', st[0:4])[0] == 1; p = 4
    p = 0; p += 4
    return node()

def u32(b): return struct.unpack('>I', b[:4])[0]

def panel_desc(stock):
    root = parse_dtb(open(stock, 'rb').read())
    panel = root['nodes']['dsi@ff450000']['nodes']['panel@0']
    P = panel['props']
    def dflt(k, d): return u32(P[k]) if k in P else d
    delays = [dflt('prepare-delay-ms', 50), dflt('reset-delay-ms', 50), dflt('init-delay-ms', 50), dflt('enable-delay-ms', 50), 20]
    fmt = ['rgb888', 'rgb666', 'rgb666_packed', 'rgb565'][u32(P['dsi,format'])]
    lanes = u32(P['dsi,lanes']); flags = u32(P['dsi,flags'])  # stock 0xa03 as is (no non-continuous-clock bit)
    tn = panel['nodes']['display-timings']; native = u32(tn['props']['native-mode'])
    modes = {}; orig = None
    for m in tn['nodes'].values():
        g = lambda k: u32(m['props'][k])
        clock = round(g('clock-frequency') / 1000)
        hor = [g('hactive'), g('hfront-porch'), g('hsync-len'), g('hback-porch')]
        ver = [g('vactive'), g('vfront-porch'), g('vsync-len'), g('vback-porch')]
        fps = clock * 1000 / (sum(hor) * sum(ver))
        if fps not in modes: modes[fps] = {'clock': clock, 'hor': hor, 'ver': ver}
        if g('phandle') == native:
            modes[fps]['default'] = True; orig = fps
    w, h = u32(P['width-mm']), u32(P['height-mm'])
    acc = ['G size=%d,%d delays=%s format=%s lanes=%d flags=0x%x' % (w, h, ','.join(map(str, delays)), fmt, lanes, flags)]
    def_fps = orig if orig else 60
    common = [50 / 1.001, 50, 50.0070, 54.8766, 57.5, 59.7275, 60 / 1.001, 60, 60.0988, 75.47, 90, 120]
    common = [f for f in common if f != orig]
    notes = []
    for t in [orig] + common:
        if not t: continue
        warn = ''
        gr = [f for f in modes if f >= t]
        if not gr:
            bm = modes[max(modes)]; clock = None
        else:
            bm = modes[min(gr)]; clock = bm['clock']
        hor = list(bm['hor']); ver = list(bm['ver'])
        ht, vt = sum(hor), sum(ver)
        perfect = t * ht * vt / 1000
        if not clock:
            warn = '(CAN FAIL) '; clock = math.ceil(perfect / 10) * 10
        elif clock > 1.25 * perfect:
            clock = math.ceil(perfect / 10) * 10
        maxvt = round(vt * 1.25)
        opts = [(abs(c * 1000 / t / v - round(c * 1000 / t / v)), c, v) for v in range(vt, maxvt + 1)
                for c in range(clock, round(1.25 * perfect), 10)
                if (c * 1000 / t / v) >= ht and (c * 1000 / t / v) < ht * 1.05]
        if not opts:
            notes.append('no mode for fps=%.6f' % t); continue
        _, nc, nv = min(opts)
        nh = round(nc * 1000 / t / nv)
        hor[2] += nh - ht; ver[2] += nv - vt
        d = ' default=1' if t == def_fps else ''
        acc.append('M clock=%d horizontal=%s vertical=%s%s' % (nc, ','.join(map(str, hor)), ','.join(map(str, ver)), d))
        notes.append('%s%.4f Hz -> clock %d' % (warn, nc * 1000 / nv / nh, nc))
    # our exact 60.000 Hz mode (24.48 MHz on the known-good 75 Hz porches); importpanel finds none
    acc.append('M clock=24480 horizontal=640,87,2,87 vertical=480,13,2,5')
    seq = bytes(P['panel-init-sequence'])
    while seq:
        cmd, wait, n = seq[0], seq[1], seq[2]; data = seq[3:3 + n]; seq = seq[3 + n:]
        acc.append('I seq=%s%s' % (data.hex(), ' wait=%d' % wait if wait else ''))
    return acc, notes

def main():
    # --otg-phy (usbdev image only): u2phy_otg (otg-port of the USB2 PHY, the PHY of the OTG controller usb@ff300000) status okay.
    # It is "disabled" in the ROCKNIX dtb, in the stock 4.4 dtb and in our normal output alike (dtc proof in the commit message), so the production dtb is unchanged;
    # a disabled PHY makes the kernel's phy_get() return -ENODEV, dwc2 then runs with no PHY (no phy init/power_on), which is not a safe base for device mode.
    otg_phy = '--otg-phy' in sys.argv
    if otg_phy: sys.argv.remove('--otg-phy')
    # --otg-peripheral (EXPERIMENT, usbdev2 spare dtb, not the default): dr_mode peripheral makes dwc2 power the PHY itself in udc_start (gadget.c:4564, phy_power_on) and
    # role-switch-default-mode peripheral makes dwc2_ovr_init set the B-session override (drd.c:32-33), so no VBUS detect (PHY bvalid) is needed. No host mode then.
    otg_peri = '--otg-peripheral' in sys.argv
    if otg_peri: sys.argv.remove('--otg-peripheral'); assert otg_phy
    rk, stock, out = sys.argv[1:4]
    dts = subprocess.run(['dtc', '-I', 'dtb', '-O', 'dts', rk], capture_output=True, text=True).stdout
    acc, notes = panel_desc(stock)
    if len(sys.argv) > 4: open(sys.argv[4], 'w').write('\n'.join(acc) + '\n# ' + '\n# '.join(notes) + '\n')
    # 1 panel
    old = 'compatible = "gameconsole,r36s-panel", "sitronix,st7703";'
    assert dts.count(old) == 1
    pd = 'panel_description = ' + ', '.join('"%s"' % a for a in acc) + ';'
    dts = dts.replace(old, 'compatible = "rocknix,generic-dsi";\n\t\t\t' + pd)
    # 2 cpu 1416
    m = re.search(r'\n\t\topp-1416000000 \{.*?\n\t\t\};\n', dts, re.S); assert m
    dts = dts.replace(m.group(0), '\n', 1)
    # 3 gpu table (L0 = highest voltage of the stock leakage rows, the safe one)
    m = re.search(r'\t\topp-560000000 \{.*?\n\t\t\};\n', dts, re.S); assert m
    gpu = ''.join('\t\topp-%d {\n\t\t\topp-hz = <0x00 0x%x>;\n\t\t\topp-microvolt = <0x%x>;\n\t\t};\n\n' % (hz, hz, uv)
                  for hz, uv in ((400000000, 1050000), (480000000, 1100000), (520000000, 1150000)))
    dts = dts.replace(m.group(0), gpu.rstrip('\n') + '\n', 1)
    # 4 verify cma and dmc
    assert 'size = <0x00 0x2000000>;\n\t\t\tlinux,cma-default;' in dts
    assert re.search(r'dmc: dmc \{.*?status = "disabled";', dts, re.S)
    # 5 battery: stock rk817 ocv_table (mV, ascending 0..100 percent) -> ROCKNIX pairs (uV percent, descending)
    s = parse_dtb(open(stock, 'rb').read())
    def find(n, key):
        if key in n['props']: return n
        for c in n['nodes'].values():
            r = find(c, key)
            if r: return r
    ocv = struct.unpack('>21I', find(s, 'ocv_table')['props']['ocv_table'])
    assert len(ocv) == 21 and list(ocv) == sorted(ocv)
    new = 'ocv-capacity-table-0 = <' + ' '.join('0x%x 0x%x' % (ocv[i] * 1000, i * 5) for i in range(20, -1, -1)) + '>;'
    m = re.search(r'ocv-capacity-table-0 = <[^>]*>;', dts); assert m
    dts = dts.replace(m.group(0), new, 1)
    a0, a1 = 'mmc0 = "/mmc@ff380000";', 'mmc1 = "/mmc@ff370000";'
    assert dts.count(a0) == 1 and dts.count(a1) == 1
    dts = dts.replace(a0, 'mmc0 = "/mmc@ff370000";').replace(a1, 'mmc1 = "/mmc@ff380000";')
    # 6 SD supplies as in the stock dtb: card I/O domain 1.8-3.3 V (ROCKNIX pins it at 1.8 V, so a 3.0 V card bus
    #   fails on writes: log "vccio_sd: Bringing 3000000uV into 1800000-1800000uV", write I/O errors), card power 3.3 V fixed
    m = re.search(r'(vccio_sd: LDO_REG5 \{.*?regulator-max-microvolt = <)0x1b7740(>;.*?regulator-suspend-microvolt = <)0x1b7740', dts, re.S); assert m
    dts = dts.replace(m.group(0), m.group(1) + '0x325aa0' + m.group(2) + '0x325aa0', 1)
    m = re.search(r'(vcc_sd: LDO_REG6 \{.*?regulator-min-microvolt = <)0x1b7740(>;\s*regulator-max-microvolt = <)0x2dc6c0(>;.*?regulator-suspend-microvolt = <)0x2dc6c0', dts, re.S); assert m
    dts = dts.replace(m.group(0), m.group(1) + '0x325aa0' + m.group(2) + '0x325aa0' + m.group(3) + '0x325aa0', 1)
    # 7 panel enable pin and panel supply as in the stock dtb (stock: enable-gpios gpio1 pin 18, vcc_lcd 3.3 V always on)
    g = re.search(r'gpio1: gpio@ff250000 \{.*?phandle = <(0x[0-9a-f]+)>', dts, re.S); assert g
    m = re.search(r'(internal_display: panel@0 \{.*?reset-gpios = <[^>]*>;)', dts, re.S); assert m
    dts = dts.replace(m.group(1), m.group(1) + '\n\t\t\tenable-gpios = <%s 0x12 0x01>;' % g.group(1), 1)
    m = re.search(r'(vcc_lcd: LDO_REG8 \{\s*regulator-name = "vcc_lcd";\s*)regulator-min-microvolt = <0x2ab980>;\s*regulator-max-microvolt = <0x2ab980>;(.*?regulator-suspend-microvolt = <)0x2ab980', dts, re.S); assert m
    dts = dts.replace(m.group(0), m.group(1) + 'regulator-min-microvolt = <0x325aa0>;\n\t\t\t\t\tregulator-max-microvolt = <0x325aa0>;\n\t\t\t\t\tregulator-always-on;\n\t\t\t\t\tregulator-boot-on;' + m.group(2) + '0x325aa0', 1)
    # 8 console wiring (stock numbers). Root fix: the ROCKNIX r36s base dts is another board's wiring; the working stock dtb has the real pins.
    sdts = subprocess.run(['dtc', '-I', 'dtb', '-O', 'dts', stock], capture_output=True, text=True).stdout
    def banks(t):
        d = {}
        for i in range(4):
            mm = re.search(r'gpio%d: gpio[0-9]*@[0-9a-f]+ \{.*?phandle = <(0x[0-9a-f]+)>' % i, t, re.S); assert mm
            d[mm.group(1)] = i
        return d
    sb, nb = banks(sdts), banks(dts)
    nph = {v: k for k, v in nb.items()}
    def blk(t, head):
        i = t.index(head); j = t.index('\n\t};\n', i); return i, j + 5
    def sws(t):
        i, j = blk(t, 'joypad: odroidgo3-joypad {'); r = {}
        for mm in re.finditer(r'\t\t(sw\d+) \{\s*gpios = <(0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+)>;\s*label = "[^"]*";\s*linux,code = <(0x[0-9a-f]+)>;', t[i:j]):
            r[mm.group(1)] = (mm.group(2), int(mm.group(3), 16), int(mm.group(4), 16), int(mm.group(5), 16))
        return r
    ssw, nsw = sws(sdts), sws(dts)
    scode = {v[3]: k for k, v in ssw.items()}
    assert len(scode) == len(ssw) and len(nsw) == len(ssw)
    used = set(); mapping = {}
    for k, v in nsw.items():
        sk = scode.get(v[3], k)  # same key code = same button; stock F1..F5 codes differ, then same swN name
        assert sk in ssw and sk not in used, (k, sk); used.add(sk); mapping[k] = sk
    def gp(bank, pin, fl): return '<%s 0x%02x 0x%02x>' % (nph[bank], pin, fl)
    ji, jj = blk(dts, 'joypad: odroidgo3-joypad {'); jb = dts[ji:jj]
    for k, sk in mapping.items():
        h, pin, fl, _ = ssw[sk]
        jb, n = re.subn(r'(\t\t%s \{\s*gpios = )<[^>]*>' % k, lambda mm: mm.group(1) + gp(sb[h], pin, fl), jb); assert n == 1
    a, b_ = blk(sdts, 'joypad: odroidgo3-joypad {'); sj = sdts[a:b_]
    for prop in ('amux-a-gpios', 'amux-b-gpios', 'amux-en-gpios'):
        ms = re.search(prop + r' = <(0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+)>', sj); assert ms
        jb, n = re.subn(prop + r' = <[^>]*>', lambda mm: prop + ' = ' + gp(sb[ms.group(1)], int(ms.group(2), 16), int(ms.group(3), 16)), jb); assert n == 1
    dts = dts[:ji] + jb + dts[jj:]
    # volume keys: stock odroidgo3-keys VOLUP gpio3 22, VOLDN gpio3 21 (flag 1); matched by linux,code 0x73 up / 0x72 down
    si, sj2 = blk(sdts, 'gpio_keys: odroidgo3-keys {'); sk_ = sdts[si:sj2]
    vol = {}
    for mm in re.finditer(r'linux,code = <(0x[0-9a-f]+)>;\s*gpios = <(0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+)>', sk_):
        vol[int(mm.group(1), 16)] = (sb[mm.group(2)], int(mm.group(3), 16), int(mm.group(4), 16))
    vi, vj = blk(dts, 'gpio-keys-vol {'); vb = dts[vi:vj]
    for code in (0x72, 0x73):
        bk, pin, fl = vol[code]
        vb, n = re.subn(r'(gpios = )<[^>]*>(;\s*label = "[A-Z]+";\s*linux,code = <0x%x>)' % code, lambda mm: mm.group(1) + gp(bk, pin, fl) + mm.group(2), vb); assert n == 1
    dts = dts[:vi] + vb + dts[vj:]
    # TF2 (sdio, ff380000) card detect: stock gpio0 pin 10 active low
    ms = re.search(r'sdio: dwmmc@ff380000 \{.*?cd-gpios = <(0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+)>', sdts, re.S); assert ms
    m = re.search(r'(sdio: mmc@ff380000 \{.*?cd-gpios = )<[^>]*>', dts, re.S); assert m
    dts = dts.replace(m.group(0), m.group(1) + gp(sb[ms.group(1)], int(ms.group(2), 16), int(ms.group(3), 16)), 1)
    # blue LED: stock heartbeat LED gpio0 pin 1 (same pin as the charger chg_led_gpio); frees gpio0:17 for the stick mux enable
    ms = re.search(r'heartbeat \{[^}]*?gpios = <(0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+)>', sdts); assert ms
    m = re.search(r'(blue_led: led-0 \{.*?gpios = )<[^>]*>', dts, re.S); assert m
    dts = dts.replace(m.group(0), m.group(1) + gp(sb[ms.group(1)], int(ms.group(2), 16), int(ms.group(3), 16)), 1)
    # status LEDs (owner 2026-12-04). LED A (blue, gpio0 pin 1): on from the kernel start, scripts turn it off when the menu is up and on again
    # at shutdown; retain-state-shutdown (drivers/leds/leds-gpio.c) keeps it on through the driver's shutdown hook, which otherwise sets it off.
    # LED B (power, gpio2 pin 13 = stock gpio77, on from hardware at power-on) becomes a normal LED class device r36:power so the low-battery
    # script can drive it by sysfs (the old /sys/class/gpio/gpio77 does not exist on kernel 7). gpio2 pin 13 is used only by the disabled pwm2 pinctrl group.
    old = '\t\t\tlinux,default-trigger = "heartbeat";\n'
    assert dts.count('heartbeat') == 1 and dts.count(old) == 1
    dts = dts.replace(old, '\t\t\tlabel = "r36:status";\n\t\t\tdefault-state = "on";\n\t\t\tretain-state-shutdown;\n', 1)
    m = re.search(r'blue_led: led-0 \{[^}]*\};\n', dts); assert m
    dts = dts[:m.end()] + '\n\t\tpower_led: led-1 {\n\t\t\tgpios = ' + gp(2, 13, 0) + ';\n\t\t\tlabel = "r36:power";\n\t\t\tdefault-state = "on";\n\t\t};\n' + dts[m.end():]
    # pinctrl groups: name exactly the pins now used (pull-up bias phandle as in the ROCKNIX groups)
    def pins_of(t):
        return sorted(set((nb[mm.group(1)], int(mm.group(2), 16)) for mm in re.finditer(r'(?:\t\t\tgpios|\t\tsw\d+ \{\s*gpios) = <(0x[0-9a-f]+) (0x[0-9a-f]+) 0x[0-9a-f]+>', t)))
    jpins = pins_of(jb); vpins = pins_of(vb)
    def pcfg(pins): return ' '.join('0x%02x 0x%02x 0x00 0x9e' % bp for bp in pins)
    m = re.search(r'(btn_pins_vol: btn-pins-vol \{\s*rockchip,pins = <)[^>]*>', dts); assert m
    dts = dts.replace(m.group(0), m.group(1) + pcfg(vpins) + '>', 1)
    m = re.search(r'(btn_pins: btn-pins \{\s*rockchip,pins = <)[^>]*>', dts); assert m
    dts = dts.replace(m.group(0), m.group(1) + pcfg(jpins) + '>', 1)
    # 10. power chip (rk817) interrupt pin: stock gpio0 pin 7 (level low), pull-up. The ROCKNIX base has gpio0 pin 10,
    #     which on this board is the TF2 card detect; with step 8 both used pin 10 and the kernel hit an interrupt storm
    #     (IRQ 27, handler regmap_irq_thread, console photo 2026-12-03). Root fix: use the board's own pin.
    m = re.search(r'(pmic@20 \{.*?interrupts = <)0x0a( 0x08>)', dts, re.S); assert m
    dts = dts[:m.start(1)] + m.group(1) + '0x07' + m.group(2) + dts[m.end():]
    m = re.search(r'(pmic_int: pmic-int \{\s*rockchip,pins = <0x00 )0x0a( 0x00 0x9e>)', dts); assert m
    dts = dts.replace(m.group(0), m.group(1) + '0x07' + m.group(2), 1)
    # 9. speaker amp: stock codec has spk-ctl-gpios = gpio3 pin 20 active high, which the 4.4 codec driver drives only while
    #    sound plays. The new codec driver has no such property. A hog held the amp on for good, and the owner heard a
    #    constant beep from the speaker (idle noise amplified, 2026-12-03). Root fix, as ROCKNIX does on RK3326 clones
    #    (rk3326-gameconsole-eeclone.dts): a simple-audio-amplifier aux device whose enable pin follows the DAPM speaker
    #    path, so the amp is on only while a stream plays to the speaker (+ the 5 s power-down delay).
    g3 = re.search(r'gpio3: gpio@ff270000 \{.*?phandle = <(0x[0-9a-f]+)>', dts, re.S).group(1)
    ph = max(int(x, 16) for x in re.findall(r'phandle = <(0x[0-9a-f]+)>', dts)) + 1
    amp = ('\tspk_amp: audio-amplifier {\n\t\tcompatible = "simple-audio-amplifier";\n\t\tenable-gpios = <%s 0x14 0x00>;\n'
           '\t\tsound-name-prefix = "Speaker Amp";\n\t\tphandle = <0x%x>;\n\t};\n\n' % (g3, ph))
    i0 = dts.index('\trk817-sound {'); dts = dts[:i0] + amp + dts[i0:]
    old = '"Speaker", "SPKO";'; assert dts.count(old) == 1
    dts = dts.replace(old, '"Speaker Amp INL", "SPKO", "Speaker Amp INR", "SPKO", "Speaker", "Speaker Amp OUTL", "Speaker", "Speaker Amp OUTR";\n\t\tsimple-audio-card,aux-devs = <0x%x>;' % ph)
    # 11. pad identity and button codes = the stock board's. Everything on the console (SDL gamecontrollerdb entry
    #     190000004b4800000011000000010000 "GO-Super Gamepad", RetroArch autoconfig "GO-Super Gamepad.cfg", flycast mapping)
    #     matches on that name/ids and on the stock codes (F1..F5 = 0x2c0..0x2c4 for select/start/L3/R3/FN). The ROCKNIX base
    #     has its own name and BTN_SELECT/START/THUMB codes, so every button index was shifted (owner: "crazy mapped", 2026-12-03).
    #     Pins were already the stock ones (step 8); only name, ids and the five codes change.
    i0 = dts.index('odroidgo3-joypad {'); i1 = dts.index('sw1 {', i0)
    hd = dts[i0:i1]
    hd = re.sub(r'joypad-name = "[^"]*"', 'joypad-name = "GO-Super Gamepad"', hd)
    hd = re.sub(r'joypad-vendor = <[^>]*>', 'joypad-vendor = <0x484b>', hd)
    hd = re.sub(r'joypad-product = <[^>]*>', 'joypad-product = <0x1100>', hd)
    hd = re.sub(r'joypad-revision = <[^>]*>', 'joypad-revision = <0x100>', hd)
    dts = dts[:i0] + hd + dts[i1:]
    for sw, code in (('sw19', '0x2c0'), ('sw22', '0x2c1'), ('sw11', '0x2c2'), ('sw12', '0x2c3'), ('sw13', '0x2c4')):
        j = dts.index('\t\t' + sw + ' {', i0)
        mm = re.compile(r'(linux,code = <)0x[0-9a-f]+>').search(dts, j); assert mm and mm.start() - j < 200
        dts = dts[:mm.start()] + mm.group(1) + code + '>' + dts[mm.end():]
    # 12. crash log kept over a reboot (pstore ramoops), same RAM region and sizes as the stock dtb (ramoops_mem
    #     region@110000, 0xf0000 bytes, record 0x20000, console 0x80000). The kernel has CONFIG_PSTORE_RAM=y but the
    #     ROCKNIX base gives it no memory, and PANIC_TIMEOUT=1 reboots 1 s after a panic, so a crash left no trace.
    assert 'ramoops' not in dts
    m = re.search(r'(\treserved-memory \{.*?ranges;\n)', dts, re.S); assert m
    dts = dts.replace(m.group(1), m.group(1) + '\n\t\tramoops@110000 {\n\t\t\tcompatible = "ramoops";\n\t\t\treg = <0x00 0x110000 0x00 0xf0000>;\n'
                      '\t\t\trecord-size = <0x20000>;\n\t\t\tconsole-size = <0x80000>;\n\t\t\tpmsg-size = <0x10000>;\n\t\t\tftrace-size = <0x00>;\n\t\t};\n', 1)
    # 13. GPU power policy always_on (ROCKNIX dtb: coarse_demand). Crash log 2026-12-03: a 32-bit game exits ->
    #     kbase_destroy_context -> kbase_pm_clock_on -> kbase_pm_init_hw -> first register write -> SError -> panic.
    #     That path only runs when the GPU was powered off while idle; always_on keeps it powered from probe on.
    assert dts.count('power_policy = "coarse_demand";') == 1
    dts = dts.replace('power_policy = "coarse_demand";', 'power_policy = "always_on";')
    # 14. No constant beep (owner tests 2026-12-04, device logs boot-5..15): the beep lasts exactly while the PMIC OTG_SWITCH is on. Two things keep it on:
    #     regulator-boot-on (the kernel switches it on at probe) and usb20_otg's vbus-supply (dwc2 enables it in host init, any role). Without a user the
    #     kernel's 30 s cleanup switches it off (boot-14: beep ended at ~31 s). Here both are dropped, so it is never switched on by the kernel.
    #     A regulator-output node gives sysfs control (echo 1 > .../state powers the OTG port for a USB Wi-Fi stick, echo 0 turns it off).
    i = dts.index('\tusb20_otg: usb@ff300000 {'); j = dts.index('\n\t};', i)
    assert dts[i:j].count('vbus-supply = <') == 1
    dts = dts[:i] + re.sub(r'\t\tvbus-supply = <[^>]*>;\n', '', dts[i:j]) + dts[j:]
    m = re.search(r'otg_switch: OTG_SWITCH \{(.*?)\};', dts, re.S); assert m and m.group(1).count('regulator-boot-on;') == 1
    ph = re.search(r'phandle = <(0x[0-9a-f]+)>', m.group(1)).group(1)
    dts = dts[:m.start(1)] + m.group(1).replace('\t\t\t\t\tregulator-boot-on;\n', '') + dts[m.end(1):]
    k = dts.rindex('};'); dts = dts[:k] + '\totg-vbus-ctl {\n\t\tcompatible = "regulator-output";\n\t\tvout-supply = <%s>;\n\t};\n' % ph + dts[k:]
    if otg_phy:
        i = dts.index('u2phy_otg: otg-port {'); j = dts.index('};', i)
        assert dts[i:j].count('status = "disabled";') == 1
        dts = dts[:i] + dts[i:j].replace('status = "disabled";', 'status = "okay";') + dts[j:]
    if otg_peri:
        i = dts.index('\tusb20_otg: usb@ff300000 {'); j = dts.index('\n\t};', i); b = dts[i:j]
        assert b.count('dr_mode = "otg";') == 1 and b.count('role-switch-default-mode = "host";') == 1
        dts = dts[:i] + b.replace('dr_mode = "otg";', 'dr_mode = "peripheral";').replace('role-switch-default-mode = "host";', 'role-switch-default-mode = "peripheral";') + dts[j:]
    open(out + '.dts', 'w').write(dts)
    r = subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb', '-o', out, out + '.dts'], capture_output=True, text=True)
    if r.returncode: print(r.stderr); sys.exit(1)
    print('wrote', out, 'panel lines', len(acc), 'modes', [n for n in notes])
main()
