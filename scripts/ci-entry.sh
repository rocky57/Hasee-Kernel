#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
[[ $(uname -m) == x86_64 && $EUID == 0 ]]
mkdir -p /out/report /out/packages /work /cache/ccache /cache/sources
trap 'df -h /work /out || true' EXIT
# Fresh, disposable Manjaro container only. Never change host packages.
pacman-key --init
pacman-key --populate archlinux manjaro
pacman -Syu --noconfirm --needed base-devel git python sudo gnupg libarchive clang llvm lld
# Caching is optional, not a new hard dependency.
if ! pacman -S --noconfirm --needed ccache; then
  echo "WARNING: ccache unavailable; ordinary compiler will be used."
fi
source "$(dirname "${BASH_SOURCE[0]}")/ci-user.sh"
ensure_builder_user
mkdir -p /etc/sudoers.d
printf 'builder ALL=(ALL) NOPASSWD: /usr/bin/pacman\n' > /etc/sudoers.d/hasee-builder
chmod 0440 /etc/sudoers.d/hasee-builder
visudo -cf /etc/sudoers.d/hasee-builder
chown -R "builder:$BUILDER_GROUP" /work /out /cache
# Keep host programs usable on the laptop too; kernel uses explicit Sandy Bridge.
runuser -u builder -- env HOME="$BUILDER_HOME" USER=builder LOGNAME=builder LC_ALL=C MANJARO_REF="${MANJARO_REF:-}" HASEE_JOBS="${HASEE_JOBS:-4}" bash /project/scripts/build.sh
