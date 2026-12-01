#!/usr/bin/env bash
# Optional add-on: the Kronos shadow forecaster (K1, src/optplat/kronos_shadow.py). Record-only: it never trades or votes.
# Installs PyTorch and Kronos's own packages into the platform's venv, clones Kronos (MIT) next to the platform and
# downloads Kronos-small and its tokenizer (about 100 MB) from Hugging Face. Run once, then add OPTPLAT_KRONOS=1 to
# config.env and restart the server. Undo: remove that line (the vendor folder and packages can stay or be deleted).
set -euo pipefail
APP="${OPTPLAT_APP:-$HOME/Applications/OptionsPlatform}"
PY="$APP/.venv/bin/python"
DIR="$APP/vendor/Kronos"
[ -x "$PY" ] || { echo "No platform venv at $APP/.venv (run deploy/install_mac.sh first)"; exit 1; }
mkdir -p "$APP/vendor"
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only --quiet; else git clone --quiet --depth 1 https://github.com/shiyu-coder/Kronos "$DIR"; fi
echo "Kronos code: $(git -C "$DIR" rev-parse --short HEAD)"
"$PY" -m pip install --quiet "torch>=2.0" "einops==0.8.1" huggingface_hub safetensors pandas
OPTPLAT_KRONOS_DIR="$DIR" "$PY" - <<'PY'
import os, sys
sys.path.insert(0, os.environ["OPTPLAT_KRONOS_DIR"])
from model import Kronos, KronosTokenizer
from optplat.kronos_shadow import MODEL_ID, TOKENIZER_ID
KronosTokenizer.from_pretrained(TOKENIZER_ID)
Kronos.from_pretrained(MODEL_ID)
print(f"Downloaded {MODEL_ID} and {TOKENIZER_ID}.")
PY
echo "Done. Add this line to ~/Library/Application Support/OptionsPlatform/config.env, then restart the server:"
echo "  OPTPLAT_KRONOS=1"
