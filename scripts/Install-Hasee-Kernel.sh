#!/usr/bin/env bash
# Run only after downloading a successful artifact from your own trusted build.
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ $EUID != 0 ]] || { echo 'Run as normal user (sudo will be requested).'; exit 1; }
. /etc/os-release
[[ ${ID:-} == manjaro && $(uname -m) == x86_64 ]] || { echo 'Manjaro x86_64 required'; exit 1; }
[[ $(grep -c 'model name.*i5-2450M' /proc/cpuinfo) -gt 0 ]] || { echo 'This build targets i5-2450M.'; exit 1; }
for c in python3 bsdtar pacman mkinitcpio grub-mkconfig sudo; do command -v "$c" >/dev/null; done
sha256sum -c SHA256SUMS
rel=$(python3 ./validate-packages.py .)
[[ $rel == "$(cat build-release.txt)" ]]
stock=$(pacman -Q linux618)
[[ -s /boot/vmlinuz-6.18-x86_64 ]]
stockhash=$(sha256sum /boot/vmlinuz-6.18-x86_64)
[[ $(df -Pk /boot | awk 'END{print $4}') -ge 524288 ]] || { echo 'Need 512 MiB free on /boot'; exit 1; }
# Keep signature policy, original packages, and original GRUB default settings.
sudo pacman -U ./*.pkg.tar.zst
[[ $(pacman -Q linux618) == "$stock" && $(sha256sum /boot/vmlinuz-6.18-x86_64) == "$stockhash" ]] || { echo 'Stock kernel changed unexpectedly. Do not reboot.'; exit 1; }
[[ -d /usr/lib/modules/$rel/build && -s /etc/mkinitcpio.d/linux618-hasee.preset ]] || { echo 'Missing custom preset/headers; keep booting stock.'; exit 1; }
# Manjaro preset is trusted local system configuration.
if command -v dkms >/dev/null; then
  sudo dkms autoinstall -k "$rel" || echo 'WARNING: DKMS failed; check the legacy GPU drivers.'
  dkms status || true
fi
sudo mkinitcpio -p linux618-hasee
[[ -s /boot/vmlinuz-6.18-hasee-x86_64 && -s /boot/initramfs-6.18-hasee-x86_64.img ]]
sudo grub-mkconfig -o /boot/grub/grub.cfg
sudo grep -q 'vmlinuz-6.18-hasee-x86_64' /boot/grub/grub.cfg
sudo grep -q 'vmlinuz-6.18-x86_64' /boot/grub/grub.cfg
for m in nvidia bbswitch; do
  if ! modinfo -k "$rel" "$m" >/dev/null 2>&1; then
    echo "WARNING: $m not available for $rel. Legacy NVIDIA/Bumblebee not verified."
    echo 'Keep stock kernel available; do not assume discrete graphics or power switching works.'
  fi
done
printf '\nInstalled %s. Original kernel preserved. No automatic reboot.\n' "$rel"
echo 'Select the hasee kernel in GRUB Advanced options for a trial boot.'
# GPU helper is optional for boot; artifact checksum was verified above.
# No live driver switching or extra package installs during kernel installation.
if [[ -f ./Hasee-GPU.py ]]; then
  if python3 ./Hasee-GPU.py install; then
    echo 'GPU Manager installed. After boot, run hasee-gpu doctor in KDE.'
  else
    echo 'WARNING: GPU Manager installation failed; kernel installation is unchanged.' >&2
    echo 'Retry separately: bash Install-Hasee-GPU.sh' >&2
  fi
fi
