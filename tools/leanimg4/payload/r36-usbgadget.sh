#!/bin/bash
# USB gadget (network over the OTG port) through configfs, for kernel 7.1.2 which has no g_ether module but has configfs, libcomposite, u_ether and usb_f_ecm built in (modules.builtin).
# Sourced by "USB Network Mode.sh" (the image rewrites its modprobe/rmmod g_ether calls to these functions). The host sees a CDC ECM network card; the
# handheld side is usb0 (u_ether names it usb0 for the first function), the same name the script already uses. ECM works on Linux and macOS hosts; Windows has no ECM driver.
# Test overrides: R36_GADGET_DIR (replaces /sys/kernel/config/usb_gadget; no modprobe, no mount), R36_UDC (UDC name when /sys/class/udc has none), R36_SUDO (default sudo; "" in tests as root).
R36_GADGET_NAME=r36net
r36_gdir() { echo "${R36_GADGET_DIR:-/sys/kernel/config/usb_gadget}/$R36_GADGET_NAME"; }
r36_sudo() { if [ "${R36_SUDO+x}" = x ]; then "$@"; else sudo "$@"; fi; }
r36_gadget_loaded() { local g; g=$(r36_gdir); [ -d "$g" ] && [ -n "$(cat "$g/UDC" 2>/dev/null)" ]; }
r36_gadget_available() { [ -n "${R36_GADGET_DIR:-}" ] && return 0; grep -qw configfs /proc/filesystems; }   # configfs, libcomposite, u_ether and usb_f_ecm are built into the 7.1.2 kernel (modules.builtin); the modprobe calls below only matter for a kernel that has them as modules
r36_gadget_down() {   # unbind, unlink, remove (configfs wants the reverse order of creation)
  local g; g=$(r36_gdir); [ -d "$g" ] || return 0
  r36_sudo sh -c 'g=$1; echo "" > "$g/UDC" 2>/dev/null; rm -f "$g"/configs/c.1/ecm.usb0; rmdir "$g"/configs/c.1/strings/0x409 "$g"/configs/c.1 "$g"/functions/ecm.usb0 "$g"/strings/0x409 "$g" 2>/dev/null; rm -rf "$g" 2>/dev/null; true' sh "$g"
  return 0
}
r36_gadget_up() {     # $1 = device side MAC, $2 = host side MAC
  local g udc; g=$(r36_gdir)
  if [ -z "${R36_GADGET_DIR:-}" ]; then
    r36_sudo modprobe libcomposite 2>&1; r36_sudo modprobe usb_f_ecm 2>&1
    mountpoint -q /sys/kernel/config 2>/dev/null || r36_sudo mount -t configfs none /sys/kernel/config 2>&1
  fi
  udc=$(ls /sys/class/udc 2>/dev/null | head -1); udc=${udc:-${R36_UDC:-}}
  [ -n "$udc" ] || { echo "no UDC (USB device controller): OTG port is in host mode"; return 1; }
  r36_gadget_down
  r36_sudo sh -c '
    g=$1; dev=$2; host=$3; udc=$4
    mkdir -p "$g" && cd "$g" || exit 1
    echo 0x1d6b > idVendor; echo 0x0104 > idProduct; echo 0x0100 > bcdDevice; echo 0x0200 > bcdUSB
    mkdir -p strings/0x409 configs/c.1/strings/0x409 functions/ecm.usb0
    echo r36s0001 > strings/0x409/serialnumber; echo ArkOS > strings/0x409/manufacturer; echo R36S > strings/0x409/product
    echo "USB network" > configs/c.1/strings/0x409/configuration; echo 250 > configs/c.1/MaxPower
    echo "$dev" > functions/ecm.usb0/dev_addr; echo "$host" > functions/ecm.usb0/host_addr
    ln -s "$g/functions/ecm.usb0" configs/c.1/ecm.usb0 && echo "$udc" > UDC' sh "$g" "$1" "$2" "$udc"
}
