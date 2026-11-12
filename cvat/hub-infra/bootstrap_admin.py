"""Create and link the initial administrator inside a running CVAT container.

Compose runs this only when CVAT_ACCESS_TOKEN is empty: the connector token is
returned to the host over captured stdout and saved in .env. Kubernetes runs it on
every deployment with CVAT_ACCESS_TOKEN preset: that exact token is registered when
missing and is never printed. Existing accounts and passwords are preserved; an
account with conflicting credentials fails explicitly.
"""

import hashlib
import json
import os

import django
import psycopg

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from cvat.apps.access_tokens.models import AccessToken
from django.contrib.auth import get_user_model
from django.db import transaction


def bootstrap_administrator(preset_token: str = "") -> str:
    if preset_token and AccessToken.objects.is_valid(preset_token):
        if not AccessToken.objects.get_from_key(preset_token).owner.is_superuser:
            raise ValueError("CVAT_ACCESS_TOKEN must belong to a CVAT administrator")
        return preset_token
    username = os.environ["ADMIN_USERNAME"]
    password = os.environ["ADMIN_PASSWORD"]
    if not username or not password:
        raise ValueError(
            "ADMIN_USERNAME and ADMIN_PASSWORD must be set before administrator bootstrap"
        )
    key_hash = hashlib.sha256(os.environ["ADMIN_API_KEY"].encode()).digest()
    with (
        transaction.atomic(),
        psycopg.connect(os.environ["DATABASE_URL"]) as connection,
    ):
        row = connection.execute(
            "SELECT user_id,cvat_user_id,is_admin,disabled_at FROM users WHERE api_key_hash=%s FOR UPDATE",
            (key_hash,),
        ).fetchone()
        if row is None or not row[2] or row[3] is not None:
            raise ValueError(
                "ADMIN_API_KEY does not match an active Hub administrator; check BOOTSTRAP_ADMIN_API_KEY_HASH_HEX"
            )
        users = get_user_model()
        user = users.objects.filter(username=username).first()
        if user is None:
            if row[1] is not None:
                raise ValueError(
                    "Hub administrator is already linked; set ADMIN_USERNAME to its existing CVAT username"
                )
            user = users.objects.create_superuser(
                username=username, password=password, email=""
            )
        elif (
            not user.is_active
            or not user.is_superuser
            or not user.check_password(password)
        ):
            raise ValueError(
                "Existing CVAT account has different credentials or permissions; supply its correct ADMIN_USERNAME/ADMIN_PASSWORD"
            )
        if row[1] not in (None, user.pk):
            raise ValueError(
                "Hub administrator is linked to a different CVAT account; no account was changed"
            )
        connection.execute(
            "UPDATE users SET cvat_user_id=%s WHERE user_id=%s", (user.pk, row[0])
        )
        if not preset_token:
            _, token = AccessToken.objects.create_key(
                name="Dataset Hub connector", owner=user, read_only=False
            )
            return token
        prefix, _, _ = preset_token.partition(".")
        if AccessToken.objects.filter(prefix=prefix).exists():
            raise ValueError(
                "CVAT_ACCESS_TOKEN is revoked, expired or stale; set a new token value"
            )
        AccessToken.objects.create(
            name="Dataset Hub connector",
            owner=user,
            read_only=False,
            prefix=prefix,
            hashed_key=AccessToken.objects.key_generator.hash(preset_token),
        )
    if not AccessToken.objects.is_valid(preset_token):
        raise ValueError("CVAT_ACCESS_TOKEN must have the form <8-char prefix>.<secret>")
    return preset_token


if __name__ == "__main__":
    preset = os.environ.get("CVAT_ACCESS_TOKEN", "")
    token = bootstrap_administrator(preset)
    print("Administrator and connector token ready" if preset else json.dumps({"token": token}))
