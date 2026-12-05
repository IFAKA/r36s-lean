#!/usr/bin/env python3
"""Find which dArkOSen model folder has the same screen (panel) as a stock dtb.

Usage: dtbpanel.py STOCK.dtb DTB_ROOT
Prints each candidate rk3326-r36s-linux.dtb ranked by how well its panel matches.
"""
import hashlib, struct, sys
from pathlib import Path


def parse(path):
    """Return {node_path/prop: bytes} for a flattened device tree."""
    b = Path(path).read_bytes()
    magic, _, off_struct, off_str = struct.unpack(">IIII", b[:16])
    assert magic == 0xD00DFEED, path
    props, stack, i = {}, [], off_struct
    while True:
        tok = struct.unpack(">I", b[i:i + 4])[0]; i += 4
        if tok == 1:
            end = b.index(b"\0", i); stack.append(b[i:end].decode()); i = (end + 4) & ~3
        elif tok == 2:
            stack.pop()
        elif tok == 3:
            ln, no = struct.unpack(">II", b[i:i + 8]); i += 8
            name = b[off_str + no:b.index(b"\0", off_str + no)].decode()
            props["/".join(stack) + "/" + name] = b[i:i + ln]; i = (i + ln + 3) & ~3
        elif tok == 4:
            continue
        else:
            break
    return props


def panel(props):
    """Panel init bytes and 60Hz timings, the parts that differ between screens."""
    init = next((v for k, v in props.items() if k.endswith("panel@0/panel-init-sequence")), b"")
    # Prefer the 60Hz mode; otherwise take the first timing node found.
    nodes = sorted({k.rsplit("/", 1)[0] for k in props if "panel@0/display-timings/" in k
                    and k.endswith("/hactive")}, key=lambda n: not n.endswith("60Hz"))
    tim = {k.rsplit("/", 1)[1]: v for k, v in props.items() if nodes and k.rsplit("/", 1)[0] == nodes[0]}
    keys = ("clock-frequency", "hactive", "vactive", "hfront-porch", "hback-porch",
            "hsync-len", "vfront-porch", "vback-porch", "vsync-len")
    t = tuple(struct.unpack(">I", tim[k][:4])[0] if k in tim else None for k in keys)
    return init, t


stock_init, stock_t = panel(parse(sys.argv[1]))
print(f"stock: init {hashlib.md5(stock_init).hexdigest()[:8]} ({len(stock_init)} B) timings {stock_t}")
rows = []
for f in sorted(Path(sys.argv[2]).rglob("rk3326-*-linux.dtb")):
    init, t = panel(parse(f))
    score = (init == stock_init) * 2 + (t == stock_t)
    rows.append((score, f.parent.relative_to(sys.argv[2]), hashlib.md5(init).hexdigest()[:8], t))
for s, name, h, t in sorted(rows, key=lambda r: -r[0]):
    tag = {3: "SAME init+timings", 2: "same init", 1: "same timings", 0: "-"}[s]
    print(f"{tag:18} {name}  init {h} {t[:3]}")
