#!/usr/bin/env bash
# Disposable Manjaro CI container. Build two modules against a validated Hasee headers package.
set -Eeuo pipefail
export LC_ALL=C
[[ $EUID == 0 && $(uname -m) == x86_64 ]]
mkdir -p /work /out/report /out/bundle
exec > >(tee -a /out/report/modules-build.log) 2>&1
pacman-key --init
pacman-key --populate archlinux manjaro
pacman -Syu --noconfirm --needed base-devel git python kmod libarchive libelf pahole openssl
source /project/scripts/ci-user.sh
ensure_builder_user
(cd /input; sha256sum -c SHA256SUMS)
rel=$(python /project/scripts/validate-packages.py /input)
[[ $rel =~ ^6\.18\.[0-9]+[-A-Za-z0-9._]*-hasee$ && $rel == "$(cat /input/build-release.txt)" ]]
printf '%s\n' "$rel" > /out/report/kernel-release.txt
# Extract the exact custom headers, not stock Manjaro/Arch headers.
shopt -s nullglob
headers=(/input/linux618-hasee-headers-*.pkg.tar.zst)
[[ ${#headers[@]} == 1 ]]
bsdtar -xf "${headers[0]}" -C /work
K=/work/usr/lib/modules/$rel/build
[[ -s $K/Module.symvers && -s $K/.config && -f $K/Makefile ]]
[[ $(cat "$K/include/config/kernel.release") == "$rel" ]]
# Build in normal unprivileged user context; the source commit is a known
# Arch bbswitch 0.8-796 recipe for Linux 6.18.5 with compatibility patches.
mkdir -p /work/fan /work/bbswitch-recipe
cp /project/hardware/fan/{Makefile,hasee_fan.c} /work/fan/
chown -R "builder:$BUILDER_GROUP" /work /out
runuser -u builder -- env HOME="$BUILDER_HOME" LC_ALL=C bash -s -- "$K" "$rel" <<'BUILD'
set -Eeuo pipefail
K=$1; rel=$2
make -C "$K" M=/work/fan -j"$(nproc)" modules
install -m 0644 /work/fan/hasee_fan.ko /out/bundle/
# Never copy a .ko from the stock kernel or spoof vermagic. Use a pinned recipe
# and its original source checksum verification (including all patches).
cd /work/bbswitch-recipe
git init
git remote add origin https://gitlab.archlinux.org/archlinux/packaging/packages/bbswitch.git
git fetch --depth 1 origin eb7d3c37def1f755a076adb81096e514761693e0
git checkout --detach FETCH_HEAD
[[ $(git rev-parse HEAD) == eb7d3c37def1f755a076adb81096e514761693e0 ]]
git rev-parse HEAD > /out/report/bbswitch-source-commit.txt
makepkg --nobuild --nodeps --noconfirm
mapfile -t sources < <(find src -type f -name bbswitch.c)
[[ ${#sources[@]} == 1 ]]
B=$(realpath "$(dirname "${sources[0]}")")
printf 'obj-m += bbswitch.o\n' > "$B/Kbuild"
make -C "$K" M="$B" -j"$(nproc)" modules
install -m 0644 "$B/bbswitch.ko" /out/bundle/
# Archive the actual patched GPL source and its recipe for reproducibility.
mkdir -p /out/bundle/bbswitch-source
cp "$B/bbswitch.c" "$B/Kbuild" /out/bundle/bbswitch-source/
for f in Makefile README README.md; do [[ ! -f $B/$f ]] || cp "$B/$f" /out/bundle/bbswitch-source/; done
cp PKGBUILD /out/bundle/bbswitch-source/
find . -maxdepth 1 -type f -name '*.patch' -exec cp {} /out/bundle/bbswitch-source/ \;
for f in COPYING LICENSE LICENSE.txt; do [[ ! -f $B/$f ]] || cp "$B/$f" /out/bundle/bbswitch-source/; done
for m in hasee_fan bbswitch; do
  f=/out/bundle/$m.ko
  [[ $(modinfo -F name "$f") == "$m" ]]
  vermagic=$(modinfo -F vermagic "$f")
  [[ ${vermagic%% *} == "$rel" ]]
  modinfo "$f" > "/out/report/$m.modinfo.txt"
done
BUILD
cp /project/hardware/{Install-Hasee-Hardware.sh,runtime.py} /out/bundle/
cp /project/scripts/Hasee-GPU.py /out/bundle/
cp /project/docs/HARDWARE.md /out/bundle/
cp -r /project/hardware/fan /out/bundle/fan-source
printf '%s\n' "$rel" > /out/bundle/kernel-release.txt
(cd /out/bundle; find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS; sha256sum -c SHA256SUMS)
echo 'PASS: both external modules built and verified against exact Hasee kernel release'
