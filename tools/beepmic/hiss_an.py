import wave,sys,numpy as np
run=sys.argv[1]
w=wave.open(run+".wav");sr=w.getframerate();x=np.frombuffer(w.readframes(w.getnframes()),dtype=np.int16).astype(float)/32768
L=open(run+".txt").read().splitlines();t0=float(L[0].split()[1]);st={};en={}
for l in L:
    l=l.split()
    if len(l)>3 and l[0]=="T":
        t=float(l[1])-t0
        if l[2]=="regs": st[l[3]]=t
        elif l[2]=="measure-end": en[l[3]]=t
for n in st:
    s=x[int((st[n]+0.5)*sr):int(en[n]*sr)];sp=np.abs(np.fft.rfft(s*np.hanning(len(s))))**2;f=np.fft.rfftfreq(len(s),1/sr)
    tone=sp[(f>950)&(f<1050)].sum();noise=sp[((f>2000)&(f<12000))].sum();low=sp[(f>100)&(f<900)].sum()
    d=lambda v:10*np.log10(v/len(s)**2+1e-20)
    print("%-12s tone %.1f dB  noise2-12k %.1f dB  noise100-900 %.1f dB  SNR %.1f"%(n,d(tone),d(noise),d(low),d(tone)-d(noise)))
