"""Create and link the initial administrator inside a running CVAT container.

The command runs only when CVAT_ACCESS_TOKEN is empty. Existing accounts and
passwords are preserved; an account with conflicting credentials fails explicitly.
The connector token is returned to the host over captured stdout and saved in .env.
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


def bootstrap_administrator() -> str:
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
        _, token = AccessToken.objects.create_key(
            name="Dataset Hub connector", owner=user, read_only=False
        )
    return token


if __name__ == "__main__":
    print(json.dumps({"token": bootstrap_administrator()}))
