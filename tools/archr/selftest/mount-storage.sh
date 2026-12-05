# Sourced by Arch R's initramfs (scripts/init, mount_storage) instead of its own plain storage mount.
# Lives on the FAT boot partition (/flash/mount-storage.sh) so a Mac can place it. It mounts /storage exactly as
# the init would, then copies the self test (from /flash/selftest/) into /storage/.config. Nothing here may fail
# the boot: every step is allowed to fail quietly.
mount_part "$disk" "/storage" "rw,noatime"
# On the very first boot /storage is still the tiny image partition: fs-resize refuses to resize when
# /storage/.config exists, so wait until it is gone (the second boot).
if [ -d /flash/selftest ] && [ ! -e /storage/.please_resize_me ] && [ ! -e /storage/.config/selftest/done ]; then
	mkdir -p /storage/.config/selftest /storage/.config/autostart 2>/dev/null
	cp -f /flash/selftest/run.sh /flash/selftest/selftest.conf /storage/.config/selftest/ 2>/dev/null
	# keep the user's edited conf out of the way of nothing: state files (stage, tries.*, done) are never touched
	cp -f /flash/selftest/zz-selftest /storage/.config/autostart/zz-selftest 2>/dev/null
	chmod 0755 /storage/.config/selftest/run.sh /storage/.config/autostart/zz-selftest 2>/dev/null
fi
