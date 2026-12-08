#!/usr/bin/env bash
# Version finale ESA — installation et intégration : Sedrick Noiseux.
set -euo pipefail
ESA_SOURCE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$ESA_SOURCE/prog/rpi/outils/installer_final_pi.py" "$@"
