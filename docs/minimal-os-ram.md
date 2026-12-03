# Minimal OS: where the R36S RAM goes (2026-12-03)

Source: dArkOSen 4.4.189 kernel log `backup/console-run2-results/run1-20261111-153850/dmesg-start.txt`,
BO2 log `backup/device-run10/bo2zm_006.log`, stock dtb `backup/BOOT_files/rk3326-r35s-linux.dtb` (via `dtc`).

| Part | KB | Proof | Floor OS |
|---|---|---|---|
| RAM seen by kernel | 1015808 | `Memory: 905072K/1015808K available` | same |
| Held back at boot | 110736 | same line, `110736K reserved` | see below |
| - swiotlb bounce buffer | 65536 | `software IO TLB: mapped [mem 0x3ac00000-0x3ec00000] (64MB)` | ~0: all RAM is below 4 GB, so no device needs bouncing |
| - page tables for RAM (memmap) | 16352 | `DMA zone: 4088 pages used for memmap` | same |
| - kernel image | 14521 | code 9406 + rwdata 566 + rodata 2260 + init 512 + bss 1777 | smaller with board-only drivers (NOT CHECKED) |
| - initrd | 11320 | `Freeing initrd memory: 11320K` (given back at 2.6 s) | 0 net |
| - ramoops (crash log) | 960 | dtb `region@110000`, size 0xf0000 | optional |
| - other | ~2050 | rest of 110736 | same |
| Free for programs | 905072 | | |
| Free when BO2 starts | 784532 | `MemAvailable: 784532 kB` | |
| OS programs + kernel runtime | ~120540 | 905072 - 784532 | most removable (NOT CHECKED: per-program split, needs `ps` + `/proc/meminfo` on console) |

dtb reserved-memory is only ramoops (960 KB) and an empty drm-logo node, so the 64 MB swiotlb comes from the
4.4 arm64 kernel, which sets it up on every boot regardless of RAM size (newer kernels skip it when RAM fits the DMA range).

Cheapest win, no new OS: add `swiotlb=1024` (1024 slots x 2 KB = 2 MB) to the kernel command line in the BOOT
partition boot file. Expected +62 MB for programs. NOT CHECKED on device: needs one boot, then `dmesg | grep "IO TLB"`
and `MemAvailable` before/after. Writes to the card are behind the install gate, so the owner applies it.
