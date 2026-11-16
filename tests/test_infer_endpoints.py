"""OpenAI-compatible endpoint inference: HTML layout parsing, presets and the request contract, no network."""

import base64
import io
import json
import os

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from storage_api import openai_infer
from storage_api.inference_geometry import parse_regions
from storage_api.ivp import InferRequest
from storage_api.pdf_split import PdfSplitError
from storage_api.openai_infer import (HTML_LAYOUT_PROMPT, Endpoint, InferError, chat_completions_url,
    configured_endpoints, infer_endpoint)
from storage_api.routers import mlops
from storage_api.routers.mlops import EndpointInferRequest

HTML = """<div data-bbox="10 20 500 80" data-label="Title"><h1>Hoá đơn</h1></div>
<div data-label='Table' data-bbox='0,100,1000,600'><table><tr><td colspan="2">A</td></tr></table></div>
<div data-bbox="50 700 950 900" data-label="Paragraph"><div><p>nested</p></div> tail</div>"""


def test_html_layout_blocks_become_regions() -> None:
    regions = parse_regions(HTML)
    assert [(r.label, r.bbox_2d) for r in regions] == [
        ("Title", (10, 20, 500, 80)), ("Table", (0, 100, 1000, 600)), ("Paragraph", (50, 700, 950, 900))]
    assert regions[0].text == "<h1>Hoá đơn</h1>"
    assert regions[1].text.startswith("<table>") and 'colspan="2"' in regions[1].text
    assert regions[2].text == "<div><p>nested</p></div> tail"
    assert [r.label for r in parse_regions(f"```html\n{HTML}\n```")] == ["Title", "Table", "Paragraph"]
    assert parse_regions("<p>no blocks</p>") == []


@pytest.mark.parametrize("bad, message", [
    ('<div data-bbox="0 0 100" data-label="Title">x</div>', "four numbers"),
    ('<div data-bbox="0 0 1200 100" data-label="Title">x</div>', "less than or equal to 1000"),
    ('<div data-bbox="0 0 100 100">x</div>', "no data-label"),
    ('<div data-bbox="0 0 100 100" data-label="Title"><div>x</div>', "not closed"),
])
def test_bad_html_blocks_are_rejected(bad: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_regions(bad)


def test_truncated_output_keeps_finished_blocks() -> None:
    cut = '<div data-bbox="0 0 100 100" data-label="Title">A</div><div data-bbox="0 200 900 300" data-label="Table"><table><tr><td>1'
    assert [r.label for r in parse_regions(cut, truncated=True)] == ["Title"]
    with pytest.raises(ValueError, match="not closed"):
        parse_regions(cut)
    partial_box = '<div data-bbox="0 0 100 100" data-label="Title">A</div><div data-bbox="66 69 " data-label="Table">'
    assert [region.label for region in parse_regions(partial_box, truncated=True)] == ["Title"]
    with pytest.raises(ValueError, match="not closed"):
        parse_regions(partial_box)


def test_json_regions_still_parse() -> None:
    reference = '[{"label":"Text","bbox_2d":[0,0,100,100]}]'
    assert parse_regions(reference)[0].label == "Text"
    assert parse_regions(f"```json\n{reference}\n```")[0].bbox_2d == (0, 0, 100, 100)


def test_chat_completions_url() -> None:
    assert chat_completions_url("https://h") == "https://h/v1/chat/completions"
    assert chat_completions_url("https://h/v1/") == "https://h/v1/chat/completions"
    assert chat_completions_url("https://h/v1/chat/completions") == "https://h/v1/chat/completions"


def test_presets_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INFER_ENDPOINTS", raising=False)
    assert configured_endpoints() == []
    monkeypatch.setenv("INFER_ENDPOINTS", json.dumps([{"name": "chandra", "url": "https://h", "model": "chandra",
        "task": "document-layout", "prompt": "html-layout", "max_tokens": 30000, "api_key": "k"}]))
    [preset] = configured_endpoints()
    assert preset.prompt == HTML_LAYOUT_PROMPT and preset.api_key.get_secret_value() == "k"
    monkeypatch.setenv("INFER_ENDPOINTS", "nope")
    with pytest.raises(InferError, match="INFER_ENDPOINTS"):
        configured_endpoints()


def test_endpoint_request_contract() -> None:
    common = {"task": "question-answering", "prompt": "hi", "image": None, "temperature": 0}
    EndpointInferRequest(**common, max_tokens=32768, preset="chandra")
    EndpointInferRequest(**common, max_tokens=8, url="https://h", model="m")
    for extra in ({}, {"url": "https://h"}, {"url": "ftp://h", "model": "m"}, {"preset": "p", "max_tokens": 40000}):
        with pytest.raises(ValidationError):
            EndpointInferRequest(**{"max_tokens": 8, **common, **extra})


def png_data_url() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def test_infer_endpoint_posts_openai_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def fake_post(url: str, **kwargs: object) -> httpx.Response:
        calls.append((url, kwargs))
        status = 500 if kwargs["json"]["model"] == "broken" else 200
        content = HTML if kwargs["json"]["max_tokens"] > 8 else HTML[:-20]
        body = {"choices": [{"message": {"content": content}, "finish_reason": "stop" if kwargs["json"]["max_tokens"] > 8 else "length"}]} \
            if status == 200 else {"error": "k-secret boom"}
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(openai_infer.httpx, "post", fake_post)
    body = InferRequest(task="document-layout", prompt="ocr", image=png_data_url(), max_tokens=64, temperature=0)
    result = infer_endpoint(Endpoint(name="x", url="https://h", model="chandra"), body)
    url, kwargs = calls[0]
    assert url == "https://h/v1/chat/completions" and kwargs["headers"] == {}
    assert kwargs["json"]["model"] == "chandra" and kwargs["json"]["stream"] is False
    assert kwargs["json"]["messages"][0]["content"][0]["type"] == "image_url"
    assert kwargs["json"]["messages"][0]["content"][1] == {"type": "text", "text": "ocr\n"}
    assert kwargs["json"]["top_p"] == 0.1
    assert [region.label for region in result.regions] == ["Title", "Table", "Paragraph"]
    assert not result.truncated
    cut = infer_endpoint(Endpoint(name="x", url="https://h", model="chandra"), body.model_copy(update={"max_tokens": 8}))
    assert cut.truncated and [region.label for region in cut.regions] == ["Title", "Table"]
    calls.pop()

    with pytest.raises(InferError, match="status=500") as error:
        infer_endpoint(Endpoint(name="x", url="https://h", model="broken", api_key="k-secret"), body)
    assert calls[1][1]["headers"] == {"Authorization": "Bearer k-secret"}
    assert "k-secret" not in str(error.value)


def test_batch_results_become_pixel_coco_with_text() -> None:
    from storage_api.infer_worker import build_coco
    coco = build_coco([
        {"content_sha256": "a" * 64, "width": 2000, "height": 1000,
         "regions": [{"label": "Title", "bbox_2d": [100, 100, 600, 200], "text": "<h1>T</h1>"},
                     {"label": "Table", "bbox_2d": [0, 300, 1000, 900], "text": None}]},
        {"content_sha256": "b" * 64, "width": 10, "height": 10, "regions": []},
    ])
    assert coco["categories"] == [{"id": 1, "name": "Title"}, {"id": 2, "name": "Table"}]
    assert [image["file_name"] for image in coco["images"]] == ["a" * 64, "b" * 64]
    title, table = coco["annotations"]
    assert title["bbox"] == [200, 100, 1000, 100] and title["text"] == "<h1>T</h1>" and title["image_id"] == 1
    assert table["category_id"] == 2 and table["text"] == "" and table["attributes"] == {"reading_order": 1}


@pytest.mark.parametrize("orientation", range(1, 9))
def test_batch_coco_preserves_display_coordinates(orientation: int) -> None:
    from storage_api.infer_worker import build_coco

    width, height = (200, 400) if orientation >= 5 else (400, 200)
    coco = build_coco([{"content_sha256": "a" * 64, "width": width, "height": height,
        "orientation": orientation, "regions": [{"label": "Title", "bbox_2d": [100, 200, 300, 600], "text": "Title"}]}])
    assert coco["images"][0]["width"] == width and coco["images"][0]["height"] == height
    assert coco["annotations"][0]["bbox"] == [width * 0.1, height * 0.2, width * 0.2, height * 0.4]


def test_batch_images_become_supported_data_urls() -> None:
    from storage_api.infer_worker import image_data_url
    png = base64.b64decode(png_data_url().split(",", 1)[1])
    assert image_data_url(png)[0].startswith("data:image/png;base64,")
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="BMP")
    assert image_data_url(buffer.getvalue())[0].startswith("data:image/jpeg;base64,")


def test_batch_run_request_contract() -> None:
    from storage_api.routers.mlops import InferRunRequest
    common = {"dataset_id": "00000000-0000-0000-0000-000000000001", "prompt": "p", "max_tokens": 16384}
    InferRunRequest(**common, task="document-layout", preset="chandra")
    for extra in ({"task": "question-answering", "preset": "p"}, {"task": "document-layout"},
                  {"task": "document-layout", "url": "https://h"}):
        with pytest.raises(ValidationError):
            InferRunRequest(**common, **extra)


@pytest.mark.parametrize("orientation", range(1, 9))
def test_exif_photos_go_upright_and_boxes_map_back(orientation: int) -> None:
    from PIL import ImageOps
    from storage_api.inference_geometry import raw_frame_bbox
    from storage_api.ivp import upright
    raw = Image.new("RGB", (400, 200), "white")
    raw.paste((255, 0, 0), (40, 20, 120, 60))  # raw-frame box 100,100,300,300 on the 0-1000 scale
    exif = Image.Exif()
    exif[0x0112] = orientation
    buffer = io.BytesIO()
    raw.save(buffer, format="JPEG", exif=exif.tobytes())
    content, kind, seen = upright(buffer.getvalue())
    assert seen == orientation and kind == "JPEG"
    with Image.open(io.BytesIO(content)) as sent:
        assert sent.size == ImageOps.exif_transpose(Image.open(io.BytesIO(buffer.getvalue()))).size
        red = [(x, y) for x in range(sent.width) for y in range(sent.height) if sent.getpixel((x, y))[0] > 200 > sent.getpixel((x, y))[1]]
        box = [min(x for x, _ in red) * 1000 / sent.width, min(y for _, y in red) * 1000 / sent.height,
               (max(x for x, _ in red) + 1) * 1000 / sent.width, (max(y for _, y in red) + 1) * 1000 / sent.height]
    assert raw_frame_bbox(box, orientation) == pytest.approx([100, 100, 300, 300], abs=15)


def test_item_review_accepts_edits_revert_or_decision() -> None:
    from storage_api.routers.mlops import InferItemReview

    edited = InferItemReview(regions=[{"label": "Title", "bbox_2d": [10, 10, 200, 60], "text": "<h1>A</h1>"}])
    assert edited.regions[0].label == "Title" and edited.review_status is None
    assert InferItemReview(review_status="verified").regions is None
    assert InferItemReview(revert=True).revert


@pytest.mark.parametrize("body", [{}, {"revert": True, "regions": []}, {"review_status": "done"},
                                  {"regions": [{"label": "Title", "bbox_2d": [10, 10, 5, 60]}]}])
def test_item_review_rejects_empty_conflicting_or_invalid_changes(body: dict) -> None:
    from storage_api.routers.mlops import InferItemReview

    with pytest.raises(ValidationError):
        InferItemReview.model_validate(body)


def test_keep_playground_pdf_stores_by_hash_and_prunes_expired(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(mlops, "PLAYGROUND_DIR", tmp_path)
    expired = tmp_path / ("0" * 64 + ".pdf")
    expired.write_bytes(b"old")
    os.utime(expired, (0, 0))
    buffer = io.BytesIO()
    Image.new("RGB", (100, 140), "white").save(buffer, format="PDF", save_all=True, append_images=[Image.new("RGB", (100, 140), "gray")])
    digest, n_pages = mlops.keep_playground_pdf(buffer.getvalue())
    assert n_pages == 2
    assert (tmp_path / f"{digest}.pdf").read_bytes() == buffer.getvalue()
    assert not expired.exists()
    assert mlops.keep_playground_pdf(buffer.getvalue()) == (digest, 2)
    with pytest.raises(PdfSplitError):
        mlops.keep_playground_pdf(b"not a pdf")
