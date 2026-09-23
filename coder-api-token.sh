#!/usr/bin/env bash
set -euo pipefail

CODER_URL="${CODER_URL:-https://coder.vts-ai.space}"
TOKEN_NAME="${TOKEN_NAME:-dev-api}"
TOKEN_LIFETIME="${TOKEN_LIFETIME:-30d}"

command -v coder >/dev/null || {
  echo "ERROR: Chưa cài Coder CLI."
  exit 1
}

command -v curl >/dev/null || {
  echo "ERROR: Chưa cài curl."
  exit 1
}

echo "Đăng nhập Coder bằng tài khoản của bạn..."
coder login "${CODER_URL}"

TOKEN_FULL_NAME="${TOKEN_NAME}-$(date -u +%Y%m%d-%H%M%S)"

echo "Đang tạo token '${TOKEN_FULL_NAME}', thời hạn ${TOKEN_LIFETIME}..."
NEW_TOKEN="$(
  coder tokens create \
    --name "${TOKEN_FULL_NAME}" \
    --lifetime "${TOKEN_LIFETIME}"
)"

echo "Kiểm tra token bằng Coder API..."
curl --fail --silent --show-error \
  --header "Coder-Session-Token: ${NEW_TOKEN}" \
  "${CODER_URL}/api/v2/users/me" \
  >/dev/null

echo
echo "Token đã được tạo và kiểm tra thành công."
echo "Chỉ copy giá trị bên dưới vào ứng dụng cần tích hợp:"
echo
printf '%s\n' "${NEW_TOKEN}"
echo
echo "Không commit token vào Git và không gửi token qua chat."