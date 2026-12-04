#!/usr/bin/env python3
"""shot.py OUT.png: QMP screendump of the malisim VM (the virtio-gpu scanout)."""
import json, os, socket, sys
sock = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../out/malisim/qmp.sock')
c = socket.socket(socket.AF_UNIX); c.settimeout(15); c.connect(sock); f = c.makefile('rw')
f.readline(); f.write(json.dumps({'execute': 'qmp_capabilities'}) + '\n'); f.flush(); f.readline()
f.write(json.dumps({'execute': 'screendump', 'arguments': {'filename': os.path.abspath(sys.argv[1]), 'format': 'png'}}) + '\n'); f.flush()
print(f.readline().strip())
