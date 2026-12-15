#!/usr/bin/env bash
# One-command setup for a fresh machine: install Python deps into .venv
# and download the local STT/TTS models (free sources, pinned revisions,
# SHA-256 verified). Model weights are NOT in git; they land in
# data/models/ (git-ignored) unless --model-root / $VA_MODEL_ROOT says
# otherwise. Nothing here needs an account or payment.
#
#   ./setup.sh                 # deps (stt,tts,vad) + whisper-small + es/en/fr voices
#   ./setup.sh --dry-run       # print exactly what would happen, change nothing
#   ./setup.sh --voices es     # Spanish voice only (primary language)
#   ./setup.sh --skip-install  # models only (e.g. inside the Docker image,
#                              # where deps are baked in: models go to the
#                              # /app/data volume, see Dockerfile)
#
# The LLM is separate by design: install Ollama (MIT) yourself, then
#   ollama pull qwen2.5:7b     # Apache-2.0
# Embeddings need no download by default (TF-IDF RAG); the optional
# sentence-transformers extra only loads an already-cached model.
set -euo pipefail
cd "$(dirname "$0")"
REPO="$PWD"

EXTRAS="stt,tts,vad"
VOICES="es,en,fr"
MODEL_ROOT="${VA_MODEL_ROOT:-$REPO/data/models}"
PYTHON_BIN="${PYTHON:-python3}"
DRY_RUN=0
SKIP_INSTALL=0
SKIP_STT=0
SKIP_TTS=0

usage() {
  cat <<'EOF'
Usage: ./setup.sh [options]

Install dependencies into .venv and download local STT/TTS models
(~486 MB whisper-small + ~63-77 MB per Piper voice; ~689 MB total for
the default es+en+fr set). Downloads are pinned to exact revisions and
SHA-256 verified; already-present verified files are skipped.

Options:
  --dry-run          print what would happen; download/install nothing
  --skip-install     models only, do not touch .venv
  --skip-stt         do not download the faster-whisper model
  --skip-tts         do not download Piper voices
  --voices LIST      comma list of es,en,fr (default: es,en,fr)
  --extras LIST      pip extras to install (default: stt,tts,vad;
                     use all,dev for RAG engines + pytest/ruff)
  --model-root DIR   where models go (default: ./data/models,
                     or $VA_MODEL_ROOT)
  --python BIN       Python >=3.11 for the venv (default: python3)
  -h, --help         this text

After setup: ./start.sh   (it auto-detects data/models/)
LLM (separate): install Ollama, then: ollama pull qwen2.5:7b
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --skip-install) SKIP_INSTALL=1 ;;
    --skip-stt) SKIP_STT=1 ;;
    --skip-tts) SKIP_TTS=1 ;;
    --voices) VOICES="${2:?--voices needs a list like es,en}"; shift ;;
    --extras) EXTRAS="${2:?--extras needs a list like stt,tts,vad}"; shift ;;
    --model-root) MODEL_ROOT="${2:?--model-root needs a directory}"; shift ;;
    --python) PYTHON_BIN="${2:?--python needs a binary}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
  shift
done

run() {  # run, or just print under --dry-run
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] $*"; else echo "+ $*"; "$@"; fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    "$PYTHON_BIN" -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
  fi
}

download() {  # url dest — curl, else wget, else python3 stdlib (slim images)
  local url="$1" dest="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 --progress-bar -o "$dest" "$url"
  elif command -v wget >/dev/null 2>&1; then
    wget -O "$dest" "$url"
  else
    "$PYTHON_BIN" - "$url" "$dest" <<'PY'
import shutil, sys, urllib.request
with urllib.request.urlopen(sys.argv[1]) as r, open(sys.argv[2], "wb") as f:
    shutil.copyfileobj(r, f, length=1024 * 1024)
PY
  fi
}

fetch_verified() {  # url dest sha256 label
  local url="$1" dest="$2" want="$3" label="$4"
  if [ -f "$dest" ] && [ "$(sha256_of "$dest")" = "$want" ]; then
    echo "ok (already present, sha256 verified): $label"
    return 0
  fi
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] download $label"
    echo "[dry-run]   $url"
    echo "[dry-run]   -> $dest (sha256 $want)"
    return 0
  fi
  mkdir -p "$(dirname "$dest")"
  echo "downloading $label ..."
  download "$url" "$dest.part"
  local got
  got="$(sha256_of "$dest.part")"
  if [ "$got" != "$want" ]; then
    rm -f "$dest.part"
    echo "ERROR: sha256 mismatch for $label" >&2
    echo "  expected $want" >&2
    echo "  got      $got" >&2
    echo "Refusing to use an unverified model file. Re-run to retry;" >&2
    echo "if it persists, the pinned upstream revision changed." >&2
    exit 1
  fi
  mv "$dest.part" "$dest"
  echo "ok (sha256 verified): $label"
}

cat <<'EOF'
== Licence notice (models are downloaded, never redistributed by this repo) ==
- Whisper weights (OpenAI), Systran faster-whisper conversion: MIT.
- Piper TTS engine (piper-tts): GPL-3.0-or-later. Copyleft obligations
  apply if you distribute it; internal/client on-prem use is the target.
- Voice es_ES-sharvard-medium: stated CC BY 3.0 (Sharvard corpus), BUT
  reported fine-tuned from the Lessac voice (non-commercial data) --
  verify lineage before commercial use.
- Voice en_US-lessac-low: Lessac data is NON-COMMERCIAL. Do not ship
  commercially; replace the voice first.
- Voice fr_FR-siwis-medium: CC BY 4.0 (SIWIS), attribution required;
  check fine-tune lineage too.
Full inventory: README licence table. Downloading = accepting those terms.
EOF
echo

# --- 1. Python dependencies -------------------------------------------------
if [ "$SKIP_INSTALL" = 0 ]; then
  if [ "$DRY_RUN" = 0 ]; then
    "$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
      || { echo "ERROR: need Python >= 3.11 (found: $("$PYTHON_BIN" --version 2>&1))" >&2; exit 1; }
  fi
  if [ ! -x .venv/bin/python ]; then
    run "$PYTHON_BIN" -m venv .venv
  fi
  run .venv/bin/pip install -e ".[$EXTRAS]"
else
  echo "skipping dependency install (--skip-install)"
fi

# --- 2. STT model: faster-whisper "small", pinned revision ------------------
# Layout mirrors the Hugging Face cache that faster-whisper expects under
# its download_root (VA_WHISPER_MODEL_DIR), so first use needs no network.
WHISPER_REV="536b0662742c02347bc0e980a01041f333bce120"
WHISPER_BASE="https://huggingface.co/Systran/faster-whisper-small/resolve/$WHISPER_REV"
WHISPER_SNAP="$MODEL_ROOT/whisper/models--Systran--faster-whisper-small/snapshots/$WHISPER_REV"
if [ "$SKIP_STT" = 0 ]; then
  fetch_verified "$WHISPER_BASE/config.json" "$WHISPER_SNAP/config.json" \
    b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828 \
    "whisper-small config.json"
  fetch_verified "$WHISPER_BASE/model.bin" "$WHISPER_SNAP/model.bin" \
    3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671 \
    "whisper-small model.bin (~484 MB)"
  fetch_verified "$WHISPER_BASE/tokenizer.json" "$WHISPER_SNAP/tokenizer.json" \
    fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab \
    "whisper-small tokenizer.json"
  fetch_verified "$WHISPER_BASE/vocabulary.txt" "$WHISPER_SNAP/vocabulary.txt" \
    34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913 \
    "whisper-small vocabulary.txt"
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] write $MODEL_ROOT/whisper/models--Systran--faster-whisper-small/refs/main ($WHISPER_REV)"
  else
    mkdir -p "$MODEL_ROOT/whisper/models--Systran--faster-whisper-small/refs"
    printf '%s' "$WHISPER_REV" \
      > "$MODEL_ROOT/whisper/models--Systran--faster-whisper-small/refs/main"
  fi
else
  echo "skipping STT model (--skip-stt)"
fi

# --- 3. TTS voices: Piper, pinned revision ----------------------------------
PIPER_REV="58a8b9408e89ae616f72cdef2df05ebce43aa58d"
PIPER_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/$PIPER_REV"
PIPER_DIR="$MODEL_ROOT/piper"
fetch_voice() {  # lang hf-subpath stem onnx-sha256 json-sha256
  fetch_verified "$PIPER_BASE/$2/$3.onnx" "$PIPER_DIR/$3.onnx" "$4" \
    "Piper voice $3.onnx"
  fetch_verified "$PIPER_BASE/$2/$3.onnx.json" "$PIPER_DIR/$3.onnx.json" "$5" \
    "Piper voice $3.onnx.json"
}
if [ "$SKIP_TTS" = 0 ]; then
  case ",$VOICES," in
    *,es,*) fetch_voice es es/es_ES/sharvard/medium es_ES-sharvard-medium \
      234dc4cf0fdb53ccb76b9b2c4d7ef1330364762674c1b78c1b62d8608c528a54 \
      c3d92a576c2fb5ac5120c9feeb6dd09e6577a564e20c75b91981ee1ceb441a90 ;;
  esac
  case ",$VOICES," in
    *,en,*) fetch_voice en en/en_US/lessac/low en_US-lessac-low \
      f7d01dde371555732c4c314111ac79672b1a5ce2fc19266ab42178fd8df7f375 \
      45754dfdebb3b8661c3fc564713772deec6e064feeb5b4e9594857dc7305193a ;;
  esac
  case ",$VOICES," in
    *,fr,*) fetch_voice fr fr/fr_FR/siwis/medium fr_FR-siwis-medium \
      b1d946fd68d0347155fa59bce0a018924abbef3c1561181db45ca463d83963ef \
      3b3efdbcdcae930c40d8255527170ec5c87bf05e510b67f53d75fd028df40f43 ;;
  esac
  case ",$VOICES," in
    *,es,*|*,en,*|*,fr,*) ;;
    *) echo "ERROR: --voices must include at least one of es,en,fr (got: $VOICES)" >&2; exit 2 ;;
  esac
else
  echo "skipping TTS voices (--skip-tts)"
fi

echo
if [ "$DRY_RUN" = 1 ]; then
  echo "Dry run only -- nothing was installed or downloaded."
else
  echo "Setup complete. Models under: $MODEL_ROOT"
fi
cat <<EOF
The app finds these automatically via ./start.sh (data/models/), or set:
  export VA_WHISPER_MODEL_DIR="$MODEL_ROOT/whisper"
  export VA_PIPER_VOICES_DIR="$MODEL_ROOT/piper"
LLM is separate: install Ollama, then: ollama pull qwen2.5:7b  (Apache-2.0)
Start: ./start.sh
EOF
