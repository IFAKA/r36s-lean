#!/usr/bin/env python3
"""Draw a Tron Legacy style 640x480 background: cyan perspective grid, horizon glow, light beam.
Usage: make_bg.py OUT.png [--dim 0.0-1.0]   (dim darkens the whole picture so menu text stays readable)"""
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 640, 480
HORIZON = 250
VPX = W / 2
CYAN = (60, 220, 255)
ORANGE = (255, 120, 20)

def layer():
    return Image.new("RGB", (W, H), (0, 0, 0))

def glow(img, radii=(2, 6, 16), gain=(1.0, 0.9, 0.8)):
    out = np.asarray(img, dtype=np.float32)
    acc = out.copy()
    for r, g in zip(radii, gain):
        acc += np.asarray(img.filter(ImageFilter.GaussianBlur(r)), dtype=np.float32) * g
    return acc

def build(dim):
    # sky: near black blue, brighter toward the horizon
    y = np.arange(H, dtype=np.float32)[:, None]
    sky = np.clip(1 - (HORIZON - y) / HORIZON, 0, 1) ** 2.2
    base = np.zeros((H, W, 3), np.float32)
    base[..., 0] = 2 + 10 * sky
    base[..., 1] = 6 + 55 * sky
    base[..., 2] = 12 + 95 * sky
    base[HORIZON:] = (2, 4, 8)  # floor is almost black

    # grid floor
    g = layer()
    d = ImageDraw.Draw(g)
    # lines going away: spread on the bottom edge, meet at the vanishing point
    for i in range(-24, 25):
        x_bottom = VPX + i * 70
        d.line([(VPX + i * 2, HORIZON), (x_bottom, H)], fill=CYAN, width=1)
    # lines across: spacing grows toward the viewer (perspective)
    for k in range(1, 22):
        t = (k / 22) ** 2.3
        yy = HORIZON + t * (H - HORIZON)
        d.line([(0, yy), (W, yy)], fill=CYAN, width=1)
    # fade the grid out toward the horizon
    fade = np.clip((y - HORIZON) / (H - HORIZON), 0, 1) ** 0.7
    gl = glow(g) * fade[..., None]
    base += gl * 0.55

    # horizon line: bright cyan with an orange spark in the middle
    h = layer()
    hd = ImageDraw.Draw(h)
    hd.line([(0, HORIZON), (W, HORIZON)], fill=CYAN, width=2)
    base += glow(h, (3, 10, 28), (1.2, 1.0, 0.9))
    s = layer()
    sd = ImageDraw.Draw(s)
    sd.ellipse([VPX - 22, HORIZON - 3, VPX + 22, HORIZON + 3], fill=ORANGE)
    base += glow(s, (4, 12, 30), (1.3, 1.1, 0.9)) * 0.9

    # tall light beam (the Tron Legacy tower) above the vanishing point
    b = layer()
    bd = ImageDraw.Draw(b)
    bd.rectangle([VPX - 1, 0, VPX + 1, HORIZON], fill=(200, 245, 255))
    base += glow(b, (3, 9, 24), (1.0, 0.8, 0.6)) * 0.7

    # distant city: dark blocks with a few cyan window lights
    c = layer()
    cd = ImageDraw.Draw(c)
    rng = np.random.default_rng(7)
    x = 0
    while x < W:
        w = int(rng.integers(10, 28))
        hh = int(rng.integers(8, 60)) * (1.4 - abs(x - VPX) / W)
        if abs(x - VPX) > 6:
            cd.rectangle([x, HORIZON - hh, x + w, HORIZON], fill=(40, 120, 150))
        x += w + int(rng.integers(0, 6))
    cm = np.asarray(c, np.float32)
    base += np.asarray(c.filter(ImageFilter.GaussianBlur(1)), np.float32) * 0.18

    # darken the centre third a little and the whole picture by `dim` so text stays readable
    xs = np.arange(W, dtype=np.float32)[None, :]
    vig = 1 - 0.25 * np.exp(-((xs - VPX) / 220) ** 2)
    base *= vig[..., None]
    base *= (1 - dim)
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))

if __name__ == "__main__":
    out = sys.argv[1]
    dim = float(sys.argv[sys.argv.index("--dim") + 1]) if "--dim" in sys.argv else 0.0
    build(dim).save(out)
    print("wrote", out)
