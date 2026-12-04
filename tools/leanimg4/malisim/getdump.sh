#!/bin/sh
# getdump.sh RUN.OUT DIR : unpack the @@B64 tar that run_egl.sh prints into DIR
python3 -I - "$1" "$2" <<'P'
import sys,base64,io,tarfile
t=open(sys.argv[1]).read(); a=t.index('@@B64\n')+6; b=t.index('@@END')
tarfile.open(fileobj=io.BytesIO(base64.b64decode(t[a:b]))).extractall(sys.argv[2])
P
