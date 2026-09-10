"""Bootstrap Keycloak cho Label Studio tự deploy (compose service `keycloak`).

Chạy 1 lần sau `docker compose up keycloak -d` (Keycloak phải sẵn sàng trước —
script tự retry qua KeycloakApiConnector, không cần chờ tay). Idempotent: chạy
lại nhiều lần không lỗi (realm/client/user đã tồn tại thì bỏ qua, xem
keycloak_bootstrap/flow.py).

Script này KHÔNG tự lấy LABELSTUDIO_REFRESH_TOKEN — 2 hệ token khác nhau
(Keycloak vs Label Studio JWT riêng, xem keycloak_bootstrap/flow.py). Sau khi
chạy xong, làm theo hướng dẫn in ra màn hình để lấy refresh token thật.
"""

import argparse
import logging

from dataset_hub_tools.keycloak_bootstrap.api import KeycloakApiConnector
from dataset_hub_tools.keycloak_bootstrap.flow import bootstrap


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bootstrap Keycloak realm/client/user for Label Studio")
    parser.add_argument("--keycloak-url", required=True, help="vd http://localhost:8080")
    parser.add_argument("--admin-username", required=True, help="Keycloak master realm admin")
    parser.add_argument("--admin-password", required=True)
    parser.add_argument("--realm", default="documind")
    parser.add_argument("--client-id", default="labelstudio-client")
    parser.add_argument("--client-secret", required=True, help="giá trị sẽ dùng cho KEYCLOAK_CLIENT_SECRET")
    parser.add_argument("--labelstudio-url", required=True, help="vd http://localhost:8085 — dùng làm redirect URI")
    parser.add_argument("--service-username", default="dataset-hub-service")
    parser.add_argument("--service-email", default="dataset-hub-service@localhost")
    parser.add_argument("--service-password", required=True)
    parser.add_argument("--max-attempts", type=positive_integer, default=30)
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    api = KeycloakApiConnector(
        arguments.keycloak_url,
        arguments.admin_username,
        arguments.admin_password,
        arguments.max_attempts,
    )
    api.authenticate()
    bootstrap(
        api,
        arguments.realm,
        arguments.client_id,
        arguments.client_secret,
        arguments.labelstudio_url,
        arguments.service_username,
        arguments.service_email,
        arguments.service_password,
    )
    print(
        "\n"
        "Keycloak bootstrap xong. Bước còn lại (thủ công, KHÔNG tự động hoá được —\n"
        "xem cvat/cvat/apps/dataset_hub/dataset_hub_tools/keycloak_bootstrap/flow.py để biết lý do 2 hệ token khác nhau):\n"
        "\n"
        f"  1. Mở {arguments.labelstudio_url} trên trình duyệt, đăng nhập bằng\n"
        f"     username={arguments.service_username!r} / password (--service-password đã dùng ở trên).\n"
        "     Label Studio sẽ redirect qua Keycloak rồi tạo user tương ứng trong DB của nó\n"
        "     (OIDC_CREATE_USER=True).\n"
        "\n"
        "  2. Sau khi đăng nhập xong, mở Account & Settings > Personal Access Token\n"
        "     (hoặc gọi POST /api/token/ bằng session cookie vừa có) để lấy JWT refresh token.\n"
        "\n"
        "  3. Dán refresh token đó vào LABELSTUDIO_REFRESH_TOKEN trong compose.yaml,\n"
        "     restart service storage-api.\n"
    )


if __name__ == "__main__":
    main()
