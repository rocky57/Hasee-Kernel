#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
DEST=${1:?GPU artifact output directory required}
mkdir -p "$DEST"
cp "$ROOT/scripts/Hasee-GPU.py" "$ROOT/scripts/Install-Hasee-GPU.sh" "$ROOT/docs/GPU.md" "$DEST/"
(cd "$DEST"; sha256sum Hasee-GPU.py Install-Hasee-GPU.sh GPU.md > SHA256SUMS)
