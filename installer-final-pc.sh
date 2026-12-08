#!/usr/bin/env bash
# Supervision finale ESA — installation : Sedrick Noiseux.
set -euo pipefail
ESA_SOURCE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$ESA_SOURCE/prog/pc/installer_final.py" "$@"
