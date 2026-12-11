#!/bin/sh
# One-time setup for voice input: whisper.cpp (MIT) and the Whisper "small" model (MIT).
# Downloads about 190 MB for the model. Spoken replies need nothing extra.
set -eu
cd "$(dirname "$0")/.."
MODEL=models/ggml-small-q5_1.bin
SHA=ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb

command -v whisper-cli >/dev/null || brew install whisper.cpp
mkdir -p models
if [ ! -f "$MODEL" ]; then
  curl -fL --progress-bar -o "$MODEL.part" \
    https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin
  mv "$MODEL.part" "$MODEL"
fi
echo "$SHA  $MODEL" | shasum -a 256 -c -
echo "Voice input is ready. Restart NOVA."
