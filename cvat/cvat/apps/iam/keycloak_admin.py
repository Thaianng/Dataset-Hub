import logging
import time
from dataclasses import dataclass
from uuid import UUID

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class KeycloakProvisioningError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProvisionedIdentity:
    subject: UUID
    created: bool


def _profile_names(display_name: str) -> tuple[str, str]:
    name_parts = display_name.strip().rsplit(maxsplit=1)
    if len(name_parts) == 1:
        return name_parts[0], name_parts[0]
    return name_parts[1], name_parts[0]


def _request(method: str, path: str, token: str | None, body: object | None) -> requests.Response:
    base_url = settings.KEYCLOAK_SERVER_URL.split("/realms/", 1)[0]
    headers = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    last_error: requests.RequestException | None = None
    response: requests.Response | None = None
    for attempt in range(1, 4):
        try:
            response = requests.request(method, f"{base_url}{path}", json=body, headers=headers, timeout=30)
        except requests.RequestException as error:
            last_error = error
            logger.warning("Keycloak request failed", extra={"method": method, "path": path, "attempt": attempt, "error": str(error)})
            if attempt < 3:
                time.sleep(attempt)
            continue
        if response.status_code < 500:
            return response
        logger.warning("Keycloak request failed", extra={"method": method, "path": path, "status_code": response.status_code, "attempt": attempt})
        if attempt < 3:
            time.sleep(attempt)
    if response is not None:
        raise KeycloakProvisioningError(f"Keycloak {method} {path} failed after 3 attempts: status={response.status_code}, response={response.text}")
    raise KeycloakProvisioningError(f"Keycloak {method} {path} failed after 3 attempts: error={last_error}")


def _admin_token() -> str:
    response: requests.Response | None = None
    last_error: requests.RequestException | None = None
    for attempt in range(1, 4):
        try:
            response = requests.post(
                f"{settings.KEYCLOAK_SERVER_URL}/protocol/openid-connect/token",
                data={"grant_type": "client_credentials", "client_id": settings.KEYCLOAK_PROVISIONER_CLIENT_ID,
                      "client_secret": settings.KEYCLOAK_PROVISIONER_CLIENT_SECRET}, timeout=30,
            )
        except requests.RequestException as error:
            last_error = error
            logger.warning("Keycloak service authentication failed", extra={"attempt": attempt, "error": str(error)})
            if attempt < 3:
                time.sleep(attempt)
            continue
        if response.status_code < 500:
            break
        logger.warning("Keycloak service authentication failed", extra={"attempt": attempt, "status_code": response.status_code})
        if attempt < 3:
            time.sleep(attempt)
    if response is None:
        raise KeycloakProvisioningError(f"Keycloak service authentication failed after 3 attempts: error={last_error}")
    if response.status_code != 200:
        raise KeycloakProvisioningError(f"Keycloak service authentication failed: status={response.status_code}, response={response.text}")
    token = response.json().get("access_token")
    if not isinstance(token, str) or not token:
        raise KeycloakProvisioningError("Keycloak service authentication returned no access token")
    return token


def provision_identity(hub_user_id: UUID, username: str, password: str, email: str, display_name: str, role: str) -> ProvisionedIdentity:
    token = _admin_token()
    realm = settings.KEYCLOAK_REALM
    first_name, last_name = _profile_names(display_name)
    existing = _request("GET", f"/admin/realms/{realm}/users?username={username}&exact=true", token, None)
    if existing.status_code != 200:
        raise KeycloakProvisioningError(f"Keycloak user lookup failed: status={existing.status_code}, response={existing.text}")
    matches = existing.json()
    if matches:
        return ProvisionedIdentity(subject=UUID(matches[0]["id"]), created=False)

    user = {
        "username": username, "enabled": True, "emailVerified": bool(email),
        "firstName": first_name, "lastName": last_name,
        "requiredActions": [], "credentials": [{"type": "password", "value": password, "temporary": False}],
    }
    if email:
        user["email"] = email
    created = _request("POST", f"/admin/realms/{realm}/users", token, user)
    if created.status_code != 201:
        raise KeycloakProvisioningError(f"Keycloak user creation failed: status={created.status_code}, response={created.text}")
    subject = UUID(created.headers["Location"].rstrip("/").rsplit("/", 1)[1])
    role_response = _request("GET", f"/admin/realms/{realm}/roles?search={role}", token, None)
    if role_response.status_code != 200:
        delete_identity(subject)
        raise KeycloakProvisioningError(
            f"Keycloak role lookup failed: role={role!r}, status={role_response.status_code}, response={role_response.text}"
        )
    matching_roles = [candidate for candidate in role_response.json() if candidate.get("name") == role]
    if len(matching_roles) != 1:
        delete_identity(subject)
        raise KeycloakProvisioningError(f"Keycloak role does not exist: role={role!r}")
    assigned = _request("POST", f"/admin/realms/{realm}/users/{subject}/role-mappings/realm", token, matching_roles)
    if assigned.status_code != 204:
        delete_identity(subject)
        raise KeycloakProvisioningError(f"Keycloak role assignment failed: status={assigned.status_code}, response={assigned.text}")
    return ProvisionedIdentity(subject=subject, created=True)


def delete_identity(subject: UUID) -> None:
    response = _request("DELETE", f"/admin/realms/{settings.KEYCLOAK_REALM}/users/{subject}", _admin_token(), None)
    if response.status_code not in (204, 404):
        raise KeycloakProvisioningError(f"Keycloak user rollback failed: subject={subject}, status={response.status_code}, response={response.text}")


def disable_identity(subject: UUID) -> None:
    response = _request("PUT", f"/admin/realms/{settings.KEYCLOAK_REALM}/users/{subject}", _admin_token(), {"enabled": False})
    if response.status_code != 204:
        raise KeycloakProvisioningError(f"Keycloak user disable failed: subject={subject}, status={response.status_code}, response={response.text}")


def set_identity_password(subject: UUID, password: str) -> None:
    response = _request(
        "PUT",
        f"/admin/realms/{settings.KEYCLOAK_REALM}/users/{subject}/reset-password",
        _admin_token(),
        {"type": "password", "value": password, "temporary": False},
    )
    if response.status_code != 204:
        raise KeycloakProvisioningError(
            f"Keycloak password update failed: subject={subject}, "
            f"status={response.status_code}, response={response.text}"
        )


def set_identity_email(subject: UUID, email: str) -> None:
    """Keycloak rejects an address another identity already uses (409); surface that, do not overwrite it."""
    response = _request("PUT", f"/admin/realms/{settings.KEYCLOAK_REALM}/users/{subject}", _admin_token(),
                        {"email": email, "emailVerified": bool(email)})
    if response.status_code == 409:
        raise KeycloakProvisioningError(f"Email {email!r} đã được tài khoản khác sử dụng")
    if response.status_code != 204:
        raise KeycloakProvisioningError(
            f"Keycloak email update failed: subject={subject}, status={response.status_code}, response={response.text}")
