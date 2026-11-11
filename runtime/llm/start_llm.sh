#!/bin/bash
set -eu

BASE_DIR="$(cd "$(dirname "$0")" && pwd)"
LLAMA_DIR="$BASE_DIR/llama-b9245"
MODEL_PATH="/opt/smarthome-ai/models/llm/qwen2.5-0.5b-instruct-q4_0.gguf"

if [ ! -x "$LLAMA_DIR/llama-server" ]; then
  echo "llama-server not found: $LLAMA_DIR/llama-server" >&2
  exit 1
fi

if [ ! -f "$MODEL_PATH" ]; then
  echo "LLM model not found: $MODEL_PATH" >&2
  exit 1
fi

export LD_LIBRARY_PATH="$LLAMA_DIR:${LD_LIBRARY_PATH:-}"
exec "$LLAMA_DIR/llama-server" -m "$MODEL_PATH" --host 127.0.0.1 --port 8080 -c 1024 -ngl 0
