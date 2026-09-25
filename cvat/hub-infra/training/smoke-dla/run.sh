#!/usr/bin/env bash
# Chạy trong ~/Dataset-Hub/runs/<run>. GPU_COUNT card được chọn lúc chạy: card có VRAM đã dùng <= 75%,
# ưu tiên card trống nhất. ms-swift nhận số card qua NPROC_PER_NODE (torchrun), không qua YAML.
set -euo pipefail
cd "$(dirname "$0")"
GPU_COUNT="${GPU_COUNT:-1}"
mapfile -t CARDS < <(nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader,nounits \
  | awk -F', ' '$2 <= $3 * 0.75 {print $2/$3, $1}' | sort -n | awk '{print $2}' | head -n "$GPU_COUNT")
if [ "${#CARDS[@]}" -lt "$GPU_COUNT" ]; then
  echo "Only ${#CARDS[@]} card(s) at or below 75% VRAM, need $GPU_COUNT" >&2; exit 3
fi
export CUDA_VISIBLE_DEVICES="$(IFS=,; echo "${CARDS[*]}")"
if [ "$GPU_COUNT" -gt 1 ]; then export NPROC_PER_NODE="$GPU_COUNT"; fi
echo "== $(date -u +%FT%TZ) CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES NPROC_PER_NODE=${NPROC_PER_NODE:-1}"
[ -f train.jsonl ] || ../../.venv/bin/python convert.py
exec ../../.venv/bin/swift sft config.yaml
