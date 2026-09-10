"""Client HTTP gọi vision LLM để quét PII trong 1 ảnh (SEC-07).

Endpoint OpenAI-chat-completions-compatible, 1 request/response đồng bộ —
khác IDP-Prelabel-Pipeline (prelabel_client.py) không có khái niệm
session/poll, nên client này chỉ có 1 hàm.

`requests` (sync), không `httpx.AsyncClient`: cùng lý do prelabel_client.py —
storage_api gần như toàn bộ sync, song song hoá bằng ThreadPoolExecutor.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import requests


class PiiScanClientError(Exception):
    pass


def _extract_json(text: str) -> dict[str, Any]:
    """Model được prompt trả DUY NHẤT JSON, nhưng vision LLM đôi khi vẫn bọc
    thêm code fence (```json ... ```) hoặc câu dẫn — cắt phần { ... } ngoài
    cùng thay vì json.loads thẳng để không vỡ vì 1 dòng thừa trước/sau."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise PiiScanClientError(f"model response has no JSON object: text={text[:500]!r}")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise PiiScanClientError(
            f"model response is not valid JSON: text={text[:500]!r}, error={error}"
        ) from error


def scan_image(
    base_url: str,
    token: str,
    model: str,
    prompt: str,
    image_bytes: bytes,
    mime: str,
    timeout: float,
) -> dict[str, Any]:
    """POST {base_url} (OpenAI /v1/chat/completions), 1 ảnh + 1 prompt text,
    trả dict đã parse từ JSON model trả về — caller (worker) tự validate
    field has_pii có mặt và đúng kiểu bool trước khi ghi DB."""
    b64 = base64.b64encode(image_bytes).decode("ascii")
    response = requests.post(
        base_url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            ],
            "max_tokens": 8192,
        },
        timeout=timeout,
    )
    if response.status_code != 200:
        raise PiiScanClientError(
            f"model request failed: status={response.status_code}, body={response.text[:500]!r}"
        )
    body = response.json()
    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise PiiScanClientError(
            f"unexpected chat-completions response shape: body={str(body)[:500]!r}"
        ) from error
    return _extract_json(content)
