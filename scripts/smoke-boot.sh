#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
P=$(realpath "${1:-out/packages}")
R=$(realpath "${2:-out/report}")
release=$(cat "$P/build-release.txt")
python3 "$(dirname "$0")/validate-packages.py" "$P"
shopt -s nullglob
packages=("$P"/linux618-hasee-[0-9]*.pkg.tar.zst)
[[ ${#packages[@]} == 1 ]]
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
member=$(bsdtar -tf "${packages[0]}" | awk -v r="$release" '$0=="usr/lib/modules/" r "/vmlinuz" || $0=="./usr/lib/modules/" r "/vmlinuz" {print}')
[[ -n $member ]]
bsdtar -xOf "${packages[0]}" "$member" > "$d/vmlinuz"
mkdir -p "$d/root"/{bin,dev,proc,sys}
cp /bin/busybox "$d/root/bin/busybox"
ln -s busybox "$d/root/bin/sh"
cat > "$d/root/init" <<'INIT'
#!/bin/busybox sh
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
printf 'HASEE_SMOKE_OK %s\n' "$(/bin/busybox uname -r)"
/bin/busybox poweroff -f
INIT
chmod 0755 "$d/root/init"
(cd "$d/root"; find . -print0 | cpio --null -o -H newc 2>/dev/null | gzip -1) > "$d/initrd.gz"
set +e
timeout 180 qemu-system-x86_64 -machine q35,accel=tcg -cpu SandyBridge -m 1536 -smp 2 \
  -kernel "$d/vmlinuz" -initrd "$d/initrd.gz" -append 'console=ttyS0 rdinit=/init panic=1' \
  -nographic -no-reboot -monitor none 2>&1 | tee "$R/qemu-sandybridge.log"
status=${PIPESTATUS[0]}
set -e
grep -Fq "HASEE_SMOKE_OK $release" "$R/qemu-sandybridge.log" || { echo "QEMU did not boot the expected release (exit $status)"; exit 1; }
echo "PASS: Sandy Bridge QEMU boot, init executed: $release"
