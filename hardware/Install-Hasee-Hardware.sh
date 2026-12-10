#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ $EUID != 0 ]] || { echo 'Run as your regular KDE user, not root'; exit 2; }
case ${1:-install} in
  install|restore)
    sha256sum -c SHA256SUMS
    action=${1:-install}
    sudo python3 ./runtime.py "$action" --user "$(id -un)" --bundle "$PWD"
    python3 ./runtime.py "user-$action" || echo "WARNING: user-level Baloo setting not changed";;
  status)
    exec python3 ./runtime.py status;;
  *) echo 'Usage: bash Install-Hasee-Hardware.sh [install|status|restore]'; exit 2;;
esac
