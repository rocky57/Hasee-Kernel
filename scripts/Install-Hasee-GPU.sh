#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ $EUID != 0 ]] || { echo 'Run as normal user; sudo will be requested.'; exit 1; }
. /etc/os-release
[[ ${ID:-} == manjaro && $(uname -m) == x86_64 ]] || { echo 'Manjaro x86_64 required'; exit 1; }
sha256sum -c SHA256SUMS
python3 ./Hasee-GPU.py install
hasee-gpu status
