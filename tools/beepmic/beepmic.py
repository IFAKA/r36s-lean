#!/usr/bin/env python3
"""beepmic.py record SECONDS [OUT.wav] | analyze OUT.wav
Records the Mac microphone and prints, per 1 s window: loudness (dB) and the strongest tone (Hz) between 100 and 20000 Hz.
Use: console next to the Mac, start `record`, power the console on. The report shows the beep pitch and the second it stops."""
import subprocess, sys, wave
import numpy as np
def record(sec, out):
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-f","avfoundation","-i",":0","-t",str(sec),"-ar","48000","-ac","1",out],check=True)
def analyze(path):
    w = wave.open(path); sr = w.getframerate(); x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(float)/32768
    n = sr
    print("sec  dB     tone_Hz  tone_dB_above_floor")
    for i in range(len(x)//n):
        s = x[i*n:(i+1)*n]*np.hanning(n); sp = np.abs(np.fft.rfft(s)); f = np.fft.rfftfreq(n,1/sr)
        m = (f>=100)&(f<=20000); k = np.argmax(sp[m]); fl = np.median(sp[m])
        db = 20*np.log10(np.sqrt(np.mean(x[i*n:(i+1)*n]**2))+1e-9)
        print(f"{i:3d} {db:6.1f} {f[m][k]:8.0f} {20*np.log10(sp[m][k]/(fl+1e-12)):6.1f}")
if __name__ == "__main__":
    if sys.argv[1] == "record":
        out = sys.argv[3] if len(sys.argv) > 3 else "/tmp/beep.wav"; record(int(sys.argv[2]), out); analyze(out)
    else: analyze(sys.argv[2])
