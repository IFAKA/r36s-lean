#!/usr/bin/env python3 -I
"""bootsim.py BOOT.INI STAGE_DIR : follow boot.ini (setenv/run/load/fatsize/fatwrite/booti only) for 4 flag cases; check ranges."""
import sys,os,re
ini,stage=sys.argv[1:3]
sizes={'Image':25000000,'uInitrd':9000000,'rk3326-r36s-linux.dtb':70000,
 'Image.7':os.path.getsize(stage+'/KERNEL'),'initrd.7':os.path.getsize(stage+'/initrd.7'),'rk3326-y3506.dtb':os.path.getsize(stage+'/rk3326-y3506.dtb')}
OPTEE=(0x8400000,0x8400000+0x400000)  # generous 4 MB
def expand(s,env):
    return re.sub(r'\$\{(\w+)\}',lambda m:env.get(m.group(1),''),s)
def sim(flags):
    env={};loads=[];writes=[];boot=None
    lines=[l.strip() for l in open(ini) if l.strip() and not l.startswith('#')]
    def do(cmd):
        nonlocal boot
        cmd=expand(cmd,env);t=re.findall(r'"[^"]*"|\S+',cmd);t=[x.strip('"') for x in t]
        if not t: return
        c=t[0]
        if c=='setenv': env[t[1]]=' '.join(t[2:]) if len(t)>2 else ''
        elif c=='fatsize': env['filesize']='%x'%(1 if t[3] in flags else 0) if False else str(1 if t[3] in flags else 0)
        elif c=='fatwrite': writes.append(t[4]);flags.add(t[4])
        elif c=='load': loads.append((int(t[3],16),t[4]))
        elif c=='booti': boot=[int(x,16) for x in t[1:4]]
        elif c=='run':
            for n in t[1:]: do(env[n])
        elif c in('odroidgoa-uboot-config','echo','boot'): pass
        else: raise SystemExit('unknown cmd '+cmd)
    for l in lines: do(l)
    return loads,writes,boot
bad=0
for name,fl in [('no flag',set()),('use7',{'use7'}),('use7+try7 left',{'use7','try7'}),('try7 only',{'try7'})]:
    loads,w,b=sim(set(fl))
    rng=[(a,a+sizes[f],f) for a,f in loads]
    ok=all(r1[1]<=r2[0] or r2[1]<=r1[0] for i,r1 in enumerate(rng) for r2 in rng[i+1:])
    if any(f.endswith('.7') or f=='rk3326-y3506.dtb' for _,_,f in rng):
        ok=ok and all(e<=OPTEE[0] or s>=OPTEE[1] for s,e,_ in rng)
    ok=ok and b is not None and b[0]==rng[0][0]
    print('%-16s loads=%s writes=%s booti=%s %s'%(name,[(f,hex(s),hex(e)) for s,e,f in rng],w,[hex(x) for x in b],'OK' if ok else 'FAIL'))
    bad+=not ok
sys.exit(bad)
