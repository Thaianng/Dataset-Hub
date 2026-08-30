"""Unit test cho storage_api/labelstudio_client.py — mock requests trực tiếp
(unittest.mock), không có responses/requests_mock cài sẵn trong venv.

Dữ liệu regex trong test_extract_content_sha256_* lấy nguyên từ response
thật đo được khi test tay trên instance Label Studio ngoài (project tạm, đã
xoá) — không phải suy đoán.
"""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest

from storage_api.labelstudio_client import (
    ANNOTATION_WEBHOOK_ACTIONS,
    LabelStudioAuthError,
    LabelStudioClientError,
    LabelStudioConfig,
    create_webhook,
    export_coco,
    extract_content_sha256_from_coco_file_name,
    get_access_token,
    get_project_status,
    is_project_complete,
    push_tasks,
)

CONFIG = LabelStudioConfig(base_url="http://labelstudio:8000", refresh_token="refresh-abc")


def _response(status_code: int, json_body: object = None, content: bytes = b"", text: str = "") -> Mock:
    response = Mock()
    response.status_code = status_code
    response.json.return_value = json_body
    response.content = content
    response.text = text or (str(json_body) if json_body is not None else "")
    return response


class TestGetAccessToken:
    def test_success(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post:
            post.return_value = _response(200, {"access": "access-xyz"})
            token = get_access_token(CONFIG)
        assert token == "access-xyz"
        post.assert_called_once_with(
            "http://labelstudio:8000/api/token/refresh/",
            json={"refresh": "refresh-abc"},
            timeout=30.0,
        )

    def test_rejected_refresh_token_raises_auth_error(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post:
            post.return_value = _response(401, {"detail": "token invalid"})
            with pytest.raises(LabelStudioAuthError):
                get_access_token(CONFIG)

    def test_missing_access_field_raises_client_error(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post:
            post.return_value = _response(200, {})
            with pytest.raises(LabelStudioClientError):
                get_access_token(CONFIG)

    def test_server_error_raises_client_error(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post, patch(
            "storage_api.labelstudio_client.time.sleep"
        ):
            post.return_value = _response(500, text="boom")
            with pytest.raises(LabelStudioClientError):
                get_access_token(CONFIG)
        assert post.call_count == 3

    def test_retries_transient_server_error(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post, patch(
            "storage_api.labelstudio_client.time.sleep"
        ) as sleep:
            post.side_effect = [
                _response(503, text="temporarily unavailable"),
                _response(200, {"access": "access-xyz"}),
            ]
            token = get_access_token(CONFIG)
        assert token == "access-xyz"
        assert post.call_count == 2
        sleep.assert_called_once()


class TestPushTasks:
    def test_builds_correct_payload_and_headers(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post:
            post.side_effect = [
                _response(200, {"access": "access-xyz"}),
                _response(201, {"task_count": 2, "annotation_count": 0}),
            ]
            result = push_tasks(
                CONFIG,
                project_id=7,
                image_urls=["http://x/a.jpg", "http://x/b.jpg"],
            )
        assert result == {"task_count": 2, "annotation_count": 0}
        import_call = post.call_args_list[1]
        assert import_call.args[0] == "http://labelstudio:8000/api/projects/7/import"
        assert import_call.kwargs["headers"] == {"Authorization": "Bearer access-xyz"}
        assert import_call.kwargs["json"] == [
            {"data": {"image": "http://x/a.jpg"}},
            {"data": {"image": "http://x/b.jpg"}},
        ]


class TestProjectStatus:
    def test_get_project_status_returns_raw_dict(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post, patch(
            "storage_api.labelstudio_client.requests.get"
        ) as get:
            post.return_value = _response(200, {"access": "access-xyz"})
            get.return_value = _response(200, {"id": 7, "task_number": 5, "finished_task_number": 3})
            status = get_project_status(CONFIG, project_id=7)
        assert status == {"id": 7, "task_number": 5, "finished_task_number": 3}

    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            ({"task_number": 5, "finished_task_number": 5}, True),
            ({"task_number": 5, "finished_task_number": 3}, False),
            ({"task_number": 0, "finished_task_number": 0}, False),
            ({"task_number": None, "finished_task_number": None}, False),
            ({}, False),
            ({"task_number": 5, "finished_task_number": 6}, True),  # >= chứ không phải ==
        ],
    )
    def test_is_project_complete(self, status: dict, expected: bool) -> None:
        assert is_project_complete(status) is expected


class TestExportCoco:
    def test_returns_raw_bytes(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post, patch(
            "storage_api.labelstudio_client.requests.get"
        ) as get:
            post.return_value = _response(200, {"access": "access-xyz"})
            get.return_value = _response(200, content=b"PK\x03\x04fake-zip-bytes")
            content = export_coco(CONFIG, project_id=7)
        assert content == b"PK\x03\x04fake-zip-bytes"
        get_call = get.call_args
        # Mặc định CHỈ task đã gán nhãn. Đo thật trên deployment này với
        # project 3 task / 1 task đã gán: download_all_tasks=true trả 3 images
        # (2 ảnh chưa gán có width/height null), =false trả đúng 1. Sync chạy
        # tăng dần trong lúc người ta còn đang gán nên chỉ chốt phần đã có
        # người đụng vào — xem docstring export_coco().
        assert get_call.kwargs["params"] == {"exportType": "COCO", "download_all_tasks": "false"}

    def test_all_tasks_opt_in(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post, patch(
            "storage_api.labelstudio_client.requests.get"
        ) as get:
            post.return_value = _response(200, {"access": "access-xyz"})
            get.return_value = _response(200, content=b"zip")
            export_coco(CONFIG, project_id=7, all_tasks=True)
        assert get.call_args.kwargs["params"]["download_all_tasks"] == "true"


class TestCreateWebhook:
    def test_posts_project_scoped_webhook_and_returns_id(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post:
            post.side_effect = [
                _response(200, {"access": "access-xyz"}),
                _response(201, {"id": 12}),
            ]
            webhook_id = create_webhook(
                CONFIG,
                project_id=7,
                url="http://storage-api.internal:8000/v1/labelstudio/webhook",
                headers={"X-Labelstudio-Webhook-Secret": "s3cret"},
            )
        assert webhook_id == 12
        body = post.call_args.kwargs["json"]
        assert body["project"] == 7
        assert body["send_for_all_actions"] is False
        # Tên event lấy nguyên từ webhooks/models.py::WebhookAction — upstream
        # KHÔNG nhất quán số ít/số nhiều, sai tên thì API trả 400.
        assert body["actions"] == list(ANNOTATION_WEBHOOK_ACTIONS)
        assert "ANNOTATIONS_DELETED" in body["actions"]

    def test_raises_when_response_has_no_id(self) -> None:
        with patch("storage_api.labelstudio_client.requests.post") as post:
            post.side_effect = [
                _response(200, {"access": "access-xyz"}),
                _response(201, {}),
            ]
            with pytest.raises(LabelStudioClientError, match="missing id"):
                create_webhook(CONFIG, 7, "http://a.internal/hook", {})


CONTENT_SHA256 = "a" * 64


class TestExtractContentSha256FromCocoFileName:
    def test_matches_expected_format(self) -> None:
        # Hình dạng đo được thật (images/<8-hex>__<basename URL gốc>), áp
        # dụng cho basename = content_sha256 (64 hex, không đuôi file) —
        # xem push_tasks()/media proxy route.
        assert (
            extract_content_sha256_from_coco_file_name(f"images/9df97fa5__{CONTENT_SHA256}")
            == CONTENT_SHA256
        )

    def test_returns_none_for_basename_with_extension(self) -> None:
        # Đo thật trên instance ngoài: URL với đuôi file (.jpg) hoặc số trần
        # (không phải content_sha256 64-hex) tạo ra file_name không khớp mẫu
        # push_tasks() mong đợi — phải bị bỏ qua, không đoán bừa.
        assert extract_content_sha256_from_coco_file_name("images/9df97fa5__abc123deadbeef.jpg") is None
        assert extract_content_sha256_from_coco_file_name("images/433be7bd__400") is None

    def test_returns_none_for_unrecognized_shape(self) -> None:
        assert extract_content_sha256_from_coco_file_name("some/other/path.jpg") is None
        assert extract_content_sha256_from_coco_file_name("") is None
