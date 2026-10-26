"""Key information extraction (KIE) against the fine-tuned KIE model: the training prompt, rendered from a field schema.

The model (IDP-Training-Pipeline, `qwen35-4b-kie`) learned exactly one prompt per language, kept byte-identical in
`kie_prompts/extract_{vi,en}.txt` (`scripts/data/kie_prompts/` of that repo; `render_fields` and `check_answer`
mirror `scripts/data/kie_template.py`). The Hub renders the prompt on the server so the UI cannot drift from it:
images of all pages of the document go in one user turn, images first, then the prompt. The answer is the model's
JSON object as returned; mismatches with the schema are reported, never repaired.
"""

import json
import os
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

PROMPT_DIR = Path(__file__).resolve().parent / "kie_prompts"
KieType = Literal["string", "boolean", "list", "object", "table"]
KieLanguage = Literal["auto", "vi", "en"]
TYPE_LABELS = {
    "vi": {"boolean": "true/false", "list": "mảng chuỗi", "object": "object", "table": "mảng object"},
    "en": {"boolean": "true/false", "list": "array of strings", "object": "object", "table": "array of objects"},
}
PAGE_HINTS = {"vi": " ({count} trang, ảnh theo thứ tự trang)", "en": " ({count} pages, images in page order)"}
VIETNAMESE = re.compile("[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]")
MAX_FIELDS = 200  # counting child fields, like the IDP playground
MAX_DEPTH = 3


class KieField(BaseModel):
    """One field of the schema the user declares; object and table fields nest their children."""
    key: str = Field(min_length=1, max_length=100, pattern=r"\S")
    type: KieType = "string"
    description: str | None = Field(default=None, max_length=500)
    fields: list["KieField"] | None = None

    @field_validator("key", "description")
    @classmethod
    def trim(cls, value: str | None) -> str | None:
        value = " ".join(value.split()) if value else value
        return value or None

    @model_validator(mode="after")
    def children_match_type(self) -> "KieField":
        if self.type in ("object", "table"):
            if not self.fields:
                raise ValueError(f"field {self.key!r} of type {self.type} needs at least one child field")
        elif self.fields:
            raise ValueError(f"field {self.key!r} of type {self.type} cannot have child fields")
        return self


def check_schema(fields: list[KieField], path: str = "", depth: int = 1) -> int:
    """Unique keys per level, depth and total size within the model's limits; returns the field count."""
    if not fields:
        raise ValueError("declare at least one field")
    if depth > MAX_DEPTH:
        raise ValueError(f"{path}: fields nest at most {MAX_DEPTH} levels deep")
    seen: set[str] = set()
    count = 0
    for item in fields:
        if item.key in seen:
            raise ValueError(f"{path or '/'}: duplicate field name {item.key!r}")
        seen.add(item.key)
        count += 1 + (check_schema(item.fields, f"{path}/{item.key}", depth + 1) if item.fields else 0)
    if count > MAX_FIELDS:
        raise ValueError(f"at most {MAX_FIELDS} fields, counting child fields")
    return count


def configured_language() -> KieLanguage:
    """KIE_PROMPT_LANGUAGE: vi (default), en, or auto (Vietnamese diacritics in the schema pick vi)."""
    value = os.environ.get("KIE_PROMPT_LANGUAGE", "vi").strip().lower()
    if value not in ("auto", "vi", "en"):
        raise ValueError(f"KIE_PROMPT_LANGUAGE must be vi, en or auto, not {value!r}")
    return value  # type: ignore[return-value]


def detect_language(fields: list[KieField], choice: KieLanguage | None = None) -> str:
    """The prompt language: the caller's choice, else the configured one; auto looks for Vietnamese diacritics."""
    if choice is None:
        choice = configured_language()
    if choice != "auto":
        return choice

    def text(items: list[KieField]) -> str:
        return " ".join(f"{item.key} {item.description or ''} {text(item.fields or [])}" for item in items)

    return "vi" if VIETNAMESE.search(text(fields).lower()) else "en"


def render_fields(fields: list[KieField], language: str, depth: int = 0) -> list[str]:
    lines = []
    for item in fields:
        line = "  " * depth + "- " + json.dumps(item.key, ensure_ascii=False)
        if item.type != "string":
            line += f" ({TYPE_LABELS[language][item.type]})"
        if item.description:
            line += ": " + " ".join(item.description.split())
        lines.append(line)
        if item.fields:
            lines.extend(render_fields(item.fields, language, depth + 1))
    return lines


def render_extract_prompt(fields: list[KieField], language: str, page_count: int) -> str:
    template = (PROMPT_DIR / f"extract_{language}.txt").read_text(encoding="utf-8").rstrip("\n")
    pages = PAGE_HINTS[language].format(count=page_count) if page_count > 1 else ""
    return template.replace("{pages}", pages).replace("{fields}", "\n".join(render_fields(fields, language)))


def check_answer(fields: list[KieField], answer: Any, path: str = "") -> list[str]:
    """Where the answer departs from the schema (keys, order, types); empty means it matches."""
    if not isinstance(answer, dict):
        return [f"{path or '/'}: phải là object"]
    if list(answer) != [item.key for item in fields]:
        return [f"{path or '/'}: khoá không khớp schema"]
    problems = []
    for item in fields:
        value, where = answer[item.key], f"{path}/{item.key}"
        if item.type == "string" and not (value is None or isinstance(value, str)):
            problems.append(f"{where}: phải là chuỗi hoặc null")
        elif item.type == "boolean" and not isinstance(value, bool):
            problems.append(f"{where}: phải là true/false")
        elif item.type == "list" and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            problems.append(f"{where}: phải là mảng chuỗi")
        elif item.type == "object":
            problems.extend(check_answer(item.fields or [], value, where))
        elif item.type == "table":
            if not isinstance(value, list):
                problems.append(f"{where}: phải là mảng object")
            else:
                for index, row in enumerate(value):
                    problems.extend(check_answer(item.fields or [], row, f"{where}[{index}]"))
    return problems


def parse_json_object(raw: str) -> dict:
    """The first JSON object in the completion, also when the model wrapped it in a fence or a sentence."""
    text = raw.strip().lstrip("﻿")
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("the model did not return a JSON object")
