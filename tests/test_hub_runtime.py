"""Deployment checks using actual Compose parsing and isolated Docker resources."""

import hashlib
import importlib.util
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]


def runtime_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "hub_runtime", ROOT / "cvat/hub-infra/runtime.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def docker(command: list[str]) -> str:
    return subprocess.run(
        ["docker", *command], text=True, capture_output=True, check=True
    ).stdout


@pytest.mark.skipif(shutil.which("docker") is None, reason="Requires Docker Compose")
def test_environment_roundtrip_uses_compose_quoting(tmp_path: Path) -> None:
    runtime = runtime_module()
    path = tmp_path / "runtime.env"
    values = {
        "KEY": "dollar$with${NAME} and 'quotes'\\path",
        "MULTILINE": "first\nsecond",
        "EMPTY": "",
    }
    runtime.write_env(path, values)
    assert runtime.read_env(path) == values
    assert path.stat().st_mode & 0o777 == 0o600
    modified = path.stat().st_mtime_ns
    runtime.write_env(path, values)
    assert path.stat().st_mtime_ns == modified


@pytest.mark.skipif(
    os.environ.get("HUB_RUNTIME_INTEGRATION") != "1",
    reason="Requires the shared CVAT PostgreSQL image and an isolated Docker container",
)
def test_shared_cvat_postgres_initializes_both_databases() -> None:
    name = f"hub-postgres-test-{uuid4().hex[:10]}"
    password = "isolated-postgres-password"
    try:
        docker([
            "run", "-d", "--name", name,
            "--tmpfs", "/var/lib/postgresql/data",
            "-e", "POSTGRES_USER=dataset_hub",
            "-e", f"POSTGRES_PASSWORD={password}",
            "-e", "POSTGRES_DB=cvat",
            "dataset-hub-cvat-postgres:local",
        ])
        command = [
            "exec", "-e", f"PGPASSWORD={password}", name,
            "psql", "-h", "127.0.0.1", "-U", "dataset_hub", "-d", "cvat",
            "-X", "-At", "-v", "ON_ERROR_STOP=1", "-c",
            "SELECT datname FROM pg_database WHERE datname IN ('cvat','dataset_hub_storage') ORDER BY datname",
        ]
        for attempt in range(30):
            response = subprocess.run(["docker", *command], text=True, capture_output=True, check=False)
            if response.returncode == 0:
                assert response.stdout.splitlines() == ["cvat", "dataset_hub_storage"]
                break
            if attempt == 29:
                raise TimeoutError(f"Shared PostgreSQL did not initialize both databases: {response.stderr}")
            time.sleep(1)
        assert docker([
            "exec", "-e", f"PGPASSWORD={password}", name,
            "psql", "-h", "127.0.0.1", "-U", "dataset_hub", "-d", "dataset_hub_storage",
            "-X", "-At", "-v", "ON_ERROR_STOP=1", "-c", "SELECT current_user",
        ]).strip() == "dataset_hub"
    finally:
        docker(["rm", "-f", name])


@pytest.mark.skipif(
    os.environ.get("HUB_RUNTIME_INTEGRATION") != "1",
    reason="Requires isolated Docker integration",
)
def test_fresh_setup_prepares_resources_and_is_idempotent(tmp_path: Path) -> None:
    runtime = runtime_module()
    for name in (
        ".env.example",
        "cvat/docker-compose.yml",
        "cvat/hub-infra/compose.yml",
        "cvat/hub-infra/runtime.py",
    ):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    script = tmp_path / "cvat/hub-infra/runtime.py"
    env_file = tmp_path / ".env"
    command = ["python3", str(script), "setup"]
    initial = subprocess.run(command, text=True, capture_output=True, check=False)
    assert initial.returncode != 0
    assert env_file.exists()
    values = runtime.read_env(env_file)
    assert values["CVAT_ACCESS_TOKEN"] == ""
    assert all(
        values[key]
        for key in (
            "ADMIN_PASSWORD",
            "ADMIN_API_KEY",
            "NIFI_PASSWORD",
            "INTERNAL_SERVICE_KEY",
        )
    )
    assert (
        values["BOOTSTRAP_ADMIN_API_KEY_HASH_HEX"]
        == hashlib.sha256(values["ADMIN_API_KEY"].encode()).hexdigest()
    )
    original_secrets = {
        key: values[key] for key in ("ADMIN_PASSWORD", "ADMIN_API_KEY", "NIFI_PASSWORD")
    }
    current = runtime.read_env(ROOT / ".env")
    values.update(
        {
            "S3_ACCESS_KEY_ID": "configuration-test-access",
            "S3_SECRET_ACCESS_KEY": "configuration-test-secret",
            "S3_BUCKET": "configuration-test-bucket",
            "PII_SCAN_MODEL_URL": "http://model-test:8000",
            "PII_SCAN_MODEL_TOKEN": "configuration-test-token",
            "CVAT_DOCKER_SOCKET": current["CVAT_DOCKER_SOCKET"],
            "CVAT_PUBLIC_URL": "https://hub-configuration.example",
        }
    )
    prefix = f"hub-setup-test-{uuid4().hex[:10]}"
    volumes = []
    for key in values:
        if key.endswith("_VOLUME"):
            values[key] = f"{prefix}-{key.lower()}"
            volumes.append(values[key])
    values["HUB_NETWORK"] = prefix
    runtime.write_env(env_file, values)
    try:
        subprocess.run(command, text=True, capture_output=True, check=True)
        prepared = runtime.read_env(env_file)
        server = runtime.compose_config(env_file)["services"]["cvat_server"][
            "environment"
        ]
        assert server["CVAT_CSRF_TRUSTED_ORIGINS"] == prepared["CVAT_PUBLIC_URL"]
        assert server["CORS_ALLOW_ORIGINS"] == prepared["CVAT_PUBLIC_URL"]
        assert prepared["CVAT_FORWARDED_PROTO"] == "https"
        assert all(prepared[key] == value for key, value in original_secrets.items())
        modified = env_file.stat().st_mtime_ns
        subprocess.run(command, text=True, capture_output=True, check=True)
        assert env_file.stat().st_mtime_ns == modified
        assert set(volumes) <= set(
            docker(["volume", "ls", "--format", "{{.Name}}"]).splitlines()
        )
        assert prefix in docker(["network", "ls", "--format", "{{.Name}}"]).splitlines()
        invalid = {**prepared, "ADMIN_API_KEY": "incorrect-existing-key"}
        runtime.write_env(env_file, invalid)
        failed = subprocess.run(command, text=True, capture_output=True, check=False)
        assert failed.returncode != 0
        assert (
            runtime.read_env(env_file)["BOOTSTRAP_ADMIN_API_KEY_HASH_HEX"]
            == prepared["BOOTSTRAP_ADMIN_API_KEY_HASH_HEX"]
        )
    finally:
        existing = set(docker(["volume", "ls", "--format", "{{.Name}}"]).splitlines())
        for name in volumes:
            if name in existing:
                docker(["volume", "rm", name])
        if prefix in docker(["network", "ls", "--format", "{{.Name}}"]).splitlines():
            docker(["network", "rm", prefix])


@pytest.mark.skipif(
    os.environ.get("HUB_RUNTIME_INTEGRATION") != "1",
    reason="Requires an isolated PostgreSQL and the built CVAT server image",
)
def test_initial_administrator_bootstrap_with_real_databases() -> None:
    name = f"hub-admin-test-{uuid4().hex[:10]}"
    docker(["network", "create", name])
    try:
        docker(
            [
                "run",
                "-d",
                "--name",
                name,
                "--network",
                name,
                "-e",
                "POSTGRES_USER=root",
                "-e",
                "POSTGRES_PASSWORD=isolated-test-password",
                "-e",
                "POSTGRES_DB=cvat",
                "postgres:17",
            ]
        )
        for attempt in range(30):
            # The entrypoint stops its temporary Unix-socket server before TCP startup.
            status = subprocess.run(
                ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "root", "-d", "cvat"],
                capture_output=True,
                check=False,
            )
            if status.returncode == 0:
                break
            if attempt == 29:
                raise TimeoutError(f"Isolated PostgreSQL did not accept TCP connections: container={name}")
            time.sleep(1)
        docker(
            [
                "exec",
                name,
                "psql",
                "-U",
                "root",
                "-d",
                "cvat",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                "CREATE DATABASE hub;",
            ]
        )
        script = """
import hashlib,os
import django
os.environ['DJANGO_SETTINGS_MODULE']='cvat.settings.production'
django.setup()
from django.core.management import call_command
call_command('migrate',interactive=False,verbosity=0)
from storage_api.database import DatabaseConnector
database=DatabaseConnector(os.environ['DATABASE_URL'],1,2)
database.open()
try:
 namespace={'__name__':'hub_bootstrap'}
 exec(compile(BOOTSTRAP_SOURCE,'bootstrap_admin.py','exec'),namespace)
 token=namespace['bootstrap_administrator']()
 from cvat.apps.access_tokens.models import AccessToken
 from django.contrib.auth import get_user_model
 assert AccessToken.objects.is_valid(token)
 user=get_user_model().objects.get(username=os.environ['ADMIN_USERNAME'])
 assert user.is_active and user.is_superuser and user.check_password(os.environ['ADMIN_PASSWORD'])
 with database.comparison_connection() as connection:
  linked=connection.execute('SELECT cvat_user_id FROM users WHERE api_key_hash=%s',(hashlib.sha256(os.environ['ADMIN_API_KEY'].encode()).digest(),)).fetchall()
 assert linked==[(user.pk,)]
 count=AccessToken.objects.count()
 users_count=get_user_model().objects.count()
 os.environ['ADMIN_PASSWORD']='incorrect-existing-password'
 try:namespace['bootstrap_administrator']()
 except ValueError:pass
 else:raise AssertionError('Bootstrap replaced an existing password')
 assert AccessToken.objects.count()==count
 assert get_user_model().objects.count()==users_count
 print('Isolated administrator creation, Hub link, PAT and conflict handling passed')
finally:database.close()
"""
        source = (ROOT / "cvat/hub-infra/bootstrap_admin.py").read_text()
        script = f"BOOTSTRAP_SOURCE={source!r}\n" + script
        key = "isolated-admin-api-key"
        env = {
            "CVAT_POSTGRES_HOST": name,
            "CVAT_POSTGRES_USER": "root",
            "CVAT_POSTGRES_PASSWORD": "isolated-test-password",
            "CVAT_POSTGRES_DBNAME": "cvat",
            "DATABASE_URL": f"postgresql://root:isolated-test-password@{name}:5432/hub",
            "ADMIN_USERNAME": "isolated-admin",
            "ADMIN_PASSWORD": "isolated-admin-password",
            "ADMIN_API_KEY": key,
            "BOOTSTRAP_ADMIN_DISPLAY_NAME": "Isolated Administrator",
            "BOOTSTRAP_ADMIN_API_KEY_HASH_HEX": hashlib.sha256(
                key.encode()
            ).hexdigest(),
        }
        command = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            name,
            "--entrypoint",
            "python",
        ]
        for variable, value in env.items():
            command.extend(["-e", f"{variable}={value}"])
        command.extend(["dataset-hub-cvat-server:local", "-"])
        result = subprocess.run(
            command, input=script, text=True, capture_output=True, check=False
        )
        assert result.returncode == 0, result.stderr
    finally:
        docker(["rm", "-f", "-v", name])
        docker(["network", "rm", name])
