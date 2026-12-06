#!/usr/bin/env python3
import fcntl, os, subprocess, time, math, struct
def wr(reg, val):
    f = os.open("/dev/i2c-0", os.O_RDWR); fcntl.ioctl(f, 0x0706, 0x20); os.write(f, bytes([reg, val])); os.close(f)
def rd(reg):
    f = os.open("/dev/i2c-0", os.O_RDWR); fcntl.ioctl(f, 0x0706, 0x20); os.write(f, bytes([reg])); v = os.read(f, 1)[0]; os.close(f); return v
N=44100; one=b"".join(struct.pack("<hh",int(12000*math.sin(2*math.pi*1000*i/N)),int(12000*math.sin(2*math.pi*1000*i/N))) for i in range(N))
def play(sec):
    p=subprocess.Popen(["aplay","-q","-D","plughw:0,0","-t","raw","-f","S16_LE","-r","44100","-c","2"],stdin=subprocess.PIPE)
    def feed():
        for _ in range(sec): p.stdin.write(one)
        p.stdin.close()
    import threading; threading.Thread(target=feed).start(); return p
def mark(l): print("T %.2f %s" % (time.time(), l), flush=True)
subprocess.run(["amixer","-q","sset","Master","255"])
BASE={0x41:0x4c,0x40:0x65,0x38:0x20}
steps=[("tone-base",{}),("tone-r41",{0x41:0xf7}),("tone-r40",{0x40:0xa5}),("tone-r38",{0x38:0x10}),("tone-all3",{0x41:0xf7,0x40:0xa5,0x38:0x10}),("tone-base2",{})]
for name,regs in steps:
    for r,v in BASE.items(): wr(r,v)
    mark("start "+name); pr=play(8); time.sleep(2)
    for r,v in regs.items(): wr(r,v)
    mark("regs %s now=%s"%(name,{hex(r):hex(rd(r)) for r in BASE})); time.sleep(4); mark("measure-end "+name); pr.wait(); time.sleep(2)
for r,v in BASE.items(): wr(r,v)
