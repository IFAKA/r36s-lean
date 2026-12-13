#!/bin/sh
# Put our own name on the text a user can see. Run on the console as root: sh faka-brand.sh
# FAKA_ROOT=dir runs it on a copy of the files (test). Originals go to one tar first.
# Logic such as [ "$OS" == "ArkOS" ] is left alone: only shown text, file names and names change.
set -eu
R="${FAKA_ROOT:-}"
SYS="$R/opt/system"
BK="${FAKA_BACKUP:-$R/home/ark/faka-brand.before.tar}"

if [ ! -f "$BK" ]; then
	mkdir -p "$(dirname "$BK")"
	set --
	for f in opt/system etc/hostname etc/hosts usr/local/bin/r36-usbgadget.sh usr/local/bin/r36-usbdev; do
		if [ -e "${R:-}/$f" ]; then set -- "$@" "$f"; fi
	done
	tar -C "${R:-/}" --exclude='opt/system/Tools/PortMaster' -cf "$BK" "$@"
fi

# edit FILE SED-EXPRESSION: keeps mode and owner (writes into the same file)
edit() {
	if [ -f "$1" ]; then
		t=$(mktemp)
		sed -e "$2" "$1" >"$t"
		cat "$t" >"$1"
		rm -f "$t"
	fi
}

A="$SYS/Advanced"
# "dArk[A-Za-z]*" matches the old system's name without spelling it out
for f in "$A"/Backup\ d*Settings.sh "$A"/Restore\ d*Settings.sh; do
	edit "$f" 's/arkosbackup/fakabackup/g; s/lastarkosrestore/lastfakarestore/g; s/your dArk[A-Za-z]* settings/your FAKA settings/g'
done
edit "$A/Convert GIF to MP4.sh" 's/dArk[A-Za-z]* GIF/FAKA GIF/'
edit "$A/Convert Loading Animations.sh" 's/dArk[A-Za-z]* Loading/FAKA Loading/'
edit "$A/Retroarch Manager.sh" 's/"Migrate from ArkOS"/"Migrate old settings"/'
edit "$SYS/System/Boot Splash Manager.sh" 's/Description=dArk[A-Za-z]* /Description=FAKA /'
edit "$SYS/System/USB Network Mode.sh" 's/USB Network Mode - ArkOS/USB Network Mode - FAKA/'
edit "$SYS/Tools/R36 SD MP4 Video Converter.sh" 's/"dArk[A-Za-z]* Video Converter"/"FAKA Video Converter"/g'

for f in "$A"/Backup\ d*Settings.sh; do
	if [ -f "$f" ]; then mv "$f" "$A/Backup Settings.sh"; fi
done
for f in "$A"/Restore\ d*Settings.sh; do
	if [ -f "$f" ]; then mv "$f" "$A/Restore Settings.sh"; fi
done
# the tool that puts the old system's kernel back over ours leaves the menu; it is kept, not deleted
for f in "$A"/Restore\ dArk*.sh; do
	if [ -f "$f" ]; then mkdir -p "$R/home/ark/faka-hidden-tools"; mv "$f" "$R/home/ark/faka-hidden-tools/"; fi
done

for f in "$R/usr/local/bin/r36-usbgadget.sh" "$R/usr/local/bin/r36-usbdev"; do
	edit "$f" 's/echo ArkOS > \(strings\/0x409\/manufacturer\)/echo FAKA > \1/'
done

edit "$R/etc/hostname" 's/.*/faka/'
edit "$R/etc/hosts" 's/dArk[A-Za-z]*-r36/faka/g'
if [ -z "$R" ]; then hostname faka; sync; fi
echo "faka-brand: done, originals in $BK"
