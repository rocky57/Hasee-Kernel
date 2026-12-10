#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
umask 022
[[ $EUID != 0 && $(uname -m) == x86_64 ]]
R=/out/report
P=/out/packages
mkdir -p "$R" "$P" /work/build /work/downloads
exec > >(tee -a "$R/build.log") 2>&1
trap 'rc=$?; echo "Build exit=$rc"; df -h /work /out; exit "$rc"' EXIT
JOBS=${HASEE_JOBS:-4}
[[ $JOBS =~ ^[1-9][0-9]*$ ]]
UPSTREAM=https://code.manjaro.org/packages/PKGBUILDs.git
cd /work
if [[ -n ${MANJARO_REF:-} ]]; then
  [[ $MANJARO_REF =~ ^[a-fA-F0-9]{40}$ ]] || { echo 'MANJARO_REF must be a full 40-character commit'; exit 2; }
  git init upstream
  git -C upstream remote add origin "$UPSTREAM"
  git -C upstream fetch --depth 1 origin "$MANJARO_REF"
  git -C upstream checkout --detach FETCH_HEAD
else
  git clone --depth 1 --branch main "$UPSTREAM" upstream
fi
printf 'url=%s\ncommit=%s\n' "$UPSTREAM" "$(git -C upstream rev-parse HEAD)" | tee "$R/upstream.txt"
cp -a upstream/core/linux618 /work/recipe
cd /work/recipe
makepkg --printsrcinfo > .SRCINFO.original
cp .SRCINFO.original "$R/"
cp PKGBUILD "$R/PKGBUILD.original"
cp config "$R/config.original"
version=$(awk -F ' = ' '/^[[:space:]]*pkgver = /{v=$2} /^[[:space:]]*pkgrel = /{r=$2} END{print v "-" r}' .SRCINFO.original)
[[ $version == 6.18.*-* && $(vercmp "$version" 6.18.63-3) != -1 ]] || { echo "Upstream $version is older than reported installed kernel or wrong series"; exit 1; }
echo "version=$version" | tee -a "$R/upstream.txt"
python /project/scripts/profile.py recipe "$PWD" --report "$R"
bash -n PKGBUILD
makepkg --printsrcinfo > .SRCINFO.hasee
cp PKGBUILD .SRCINFO.original .SRCINFO.hasee config "$R/"
python /project/scripts/profile.py srcinfo "$PWD"
# If future upstream recipe includes PGP signatures, import only its listed keys.
while read -r key; do
  [[ -n $key ]] || continue
  [[ $key =~ ^[A-Fa-f0-9]{40,64}$ ]]
  gpg --list-keys "$key" >/dev/null 2>&1 || gpg --keyserver hkps://keyserver.ubuntu.com --recv-keys "$key" || gpg --keyserver hkps://keys.openpgp.org --recv-keys "$key"
done < <(awk -F ' = ' '/^[[:space:]]*validpgpkeys = /{print $2}' .SRCINFO.hasee)
cp /etc/makepkg.conf /work/makepkg.conf
cat >> /work/makepkg.conf <<EOF
BUILDDIR=/work/build
SRCDEST=/work/downloads
PKGDEST=/out/packages
MAKEFLAGS="-j$JOBS"
CFLAGS="-march=x86-64 -mtune=generic -O2 -pipe"
CXXFLAGS="\$CFLAGS"
RUSTFLAGS="-C target-cpu=x86-64"
COMPRESSZST=(zstd -c -T$JOBS -10 -)
PKGEXT='.pkg.tar.zst'
EOF
# Upstream makepkg handles dependencies, verifies downloads and applies patches.
# --nobuild stops after prepare(), so the CPU target can be applied to real source.
makepkg --config /work/makepkg.conf --syncdeps --nobuild --noconfirm
sudo pacman -Scc --noconfirm || true
mapfile -t roots < <(find /work/build -type f -name .config -printf '%h\n' | while read -r d; do [[ -f $d/arch/x86/Makefile && -f $d/scripts/config ]] && printf '%s\n' "$d"; done)
[[ ${#roots[@]} == 1 ]] || { echo "Expected one source tree, found ${#roots[@]}"; exit 1; }
K=${roots[0]}
python /project/scripts/profile.py cpu "$K" --report "$R"
cp "$K/.config" "$R/final.config"
python /project/scripts/profile.py validate "$K/.config"
(cd "$K"; make -s kernelrelease) | tee "$R/build-release.txt"
gcc --version | head -n1
rustc --version || true
pahole --version || true
pacman -Q > "$R/build-dependencies.txt"
df -h /work
# Do not extract/prepare again: it would discard the explicit CPU target patch.
makepkg --config /work/makepkg.conf --noextract --noconfirm
cp "$K/.config" "$R/post-build.config"
python /project/scripts/profile.py validate "$K/.config"
release=$(python /project/scripts/validate-packages.py "$P")
[[ $release == "$(cat "$R/build-release.txt")" ]]
printf '%s\n' "$release" > "$P/build-release.txt"
cp /project/scripts/Install-Hasee-Kernel.sh /project/scripts/validate-packages.py "$P/"
(cd "$P" && sha256sum ./*.pkg.tar.zst ./build-release.txt ./Install-Hasee-Kernel.sh ./validate-packages.py > SHA256SUMS)
ls -lh "$P"
echo "PASS: ready to install $release"
