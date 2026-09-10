"""Tạo realm + client + user admin cho Label Studio tự deploy, idempotent
(chạy lại không lỗi nếu đã tồn tại — API trả 409, coi là "đã có, bỏ qua").

QUAN TRỌNG — 2 hệ token KHÁC NHAU, script này chỉ lo một nửa: Keycloak phát
JWT của Keycloak khi user đăng nhập; Label Studio (label_studio/jwt_auth,
model LSAPIToken) phát JWT CỦA RIÊNG NÓ sau khi user hoàn tất luồng OIDC và
được `OIDC_CREATE_USER` tạo trong DB Label Studio — đã xác nhận bằng test
thật (JWT nhận từ Label Studio decode ra claim `user_id` số nguyên khớp
User.id trong Django, không phải sub UUID kiểu Keycloak). `refresh_token`
mà storage_api/labelstudio_client.py cần là REFRESH TOKEN CỦA LABEL STUDIO,
lấy qua `POST /api/token/` trên chính Label Studio — không lấy được trực
tiếp từ Keycloak dù bootstrap dùng chung Resource Owner Password flow ở đây.

Vì vậy bootstrap KHÔNG thể hoàn toàn không cần tay người: script này tạo
realm/client/user trên Keycloak xong, còn bước "đăng nhập user đó vào Label
Studio 1 lần rồi lấy refresh token từ Label Studio" nằm ở
cvat/cvat/apps/dataset_hub/dataset_hub_tools/bootstrap_keycloak.py::main (in hướng dẫn ra màn hình) — SAU khi cả
hai container (keycloak, labelstudio) đã chạy.
"""

from __future__ import annotations

import logging

from .api import KeycloakApiConnector

logger = logging.getLogger(__name__)


def ensure_realm(api: KeycloakApiConnector, realm: str) -> None:
    status, _, _ = api.request("POST", "/admin/realms", {"realm": realm, "enabled": True})
    logger.info("realm %s: %s", realm, "created" if status == 201 else "already exists")


def ensure_client(api: KeycloakApiConnector, realm: str, client_id: str, client_secret: str, redirect_uri: str) -> None:
    """Confidential client, standard flow (Authorization Code — dùng cho UI
    login của Label Studio) + direct access grants (Resource Owner Password —
    dùng cho script bootstrap lấy refresh token của user admin, xem
    ensure_service_account_refresh_token())."""
    status, _, _ = api.request(
        "POST",
        f"/admin/realms/{realm}/clients",
        {
            "clientId": client_id,
            "secret": client_secret,
            "enabled": True,
            "protocol": "openid-connect",
            "publicClient": False,
            "standardFlowEnabled": True,
            "directAccessGrantsEnabled": True,
            "redirectUris": [f"{redirect_uri}/*"],
            "webOrigins": [redirect_uri],
        },
    )
    logger.info("client %s: %s", client_id, "created" if status == 201 else "already exists")


def ensure_user(api: KeycloakApiConnector, realm: str, username: str, email: str, password: str) -> None:
    """firstName/lastName BẮT BUỘC phải set: Keycloak 26 bật User Profile mặc
    định với email/firstName/lastName đều required cho role `user`. Thiếu
    chúng thì user tạo ra vẫn enabled, vẫn có credential password, vẫn
    requiredActions rỗng — nhưng MỌI lần đăng nhập trả `invalid_grant:
    Account is not fully set up` (đã gặp thật khi dựng, mất công chẩn đoán vì
    thông báo lỗi không nói field nào thiếu)."""
    status, _, _ = api.request(
        "POST",
        f"/admin/realms/{realm}/users",
        {
            "username": username,
            "email": email,
            "firstName": "Dataset Hub",
            "lastName": "Service",
            "enabled": True,
            "emailVerified": True,
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    logger.info("user %s: %s", username, "created" if status == 201 else "already exists")


def bootstrap(
    api: KeycloakApiConnector,
    realm: str,
    client_id: str,
    client_secret: str,
    labelstudio_url: str,
    service_username: str,
    service_email: str,
    service_password: str,
) -> None:
    """Tạo realm + client + user service trên Keycloak. KHÔNG trả refresh
    token Label Studio — xem docstring module để biết vì sao, và
    cvat/cvat/apps/dataset_hub/dataset_hub_tools/bootstrap_keycloak.py::main cho bước tiếp theo cần làm tay."""
    ensure_realm(api, realm)
    ensure_client(api, realm, client_id, client_secret, labelstudio_url)
    ensure_user(api, realm, service_username, service_email, service_password)
