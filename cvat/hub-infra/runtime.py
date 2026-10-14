"""Prepare and operate the Compose stack using one private environment file.

Docker Compose parses dotenv files so setup and runtime use the same quoting and
interpolation rules. Setup imports the previous split configuration once, keeps
existing Docker volume names, and never replaces credentials or removes data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = (ROOT / "cvat/docker-compose.yml", ROOT / "cvat/hub-infra/compose.yml")
REQUIRED_SETTINGS = (
    "S3_ACCESS_KEY_ID",
    "S3_SECRET_ACCESS_KEY",
    "S3_BUCKET",
    "DATABASE_URL",
    "INTERNAL_SERVICE_KEY",
    "CVAT_PROXY_SECRET",
    "ADMIN_API_KEY",
    "IDP_PRELABEL_URL",
    "PII_SCAN_MODEL_URL",
    "PII_SCAN_MODEL_TOKEN",
)


def capture(command: list[str], environment: dict[str, str]) -> str:
    result = subprocess.run(
        command, cwd=ROOT, env=environment, text=True, capture_output=True, check=False
    )
    if result.returncode:
        raise RuntimeError(
            f"Command failed: {command[0:2]}, status={result.returncode}, response={result.stderr.strip()}"
        )
    return result.stdout


def object_field(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict) or not isinstance(value.get(field), dict):
        raise TypeError(
            f"Docker Compose response must contain an object: field={field}"
        )
    return value[field]


def environment_field(service: dict[str, object]) -> dict[str, str]:
    values = object_field(service, "environment")
    if any(
        not isinstance(key, str) or not isinstance(value, (str, type(None)))
        for key, value in values.items()
    ):
        raise ValueError("Docker Compose environment must contain string values")
    # Compose escapes literal dollar signs when rendering a reusable configuration.
    return {
        key: value.replace("$$", "$")
        for key, value in values.items()
        if isinstance(value, str)
    }


def read_env(path: Path) -> dict[str, str]:
    with tempfile.TemporaryDirectory(prefix="hub-env-") as directory:
        compose = Path(directory) / "compose.json"
        compose.write_text(
            json.dumps(
                {
                    "services": {
                        "env": {"image": "busybox", "env_file": [str(path.resolve())]}
                    }
                }
            )
        )
        document = json.loads(
            capture(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    str(path.resolve()),
                    "-f",
                    str(compose),
                    "config",
                    "--format",
                    "json",
                ],
                dict(os.environ),
            )
        )
    services = object_field(document, "services")
    return environment_field(object_field(services, "env"))


def write_env(path: Path, values: dict[str, str]) -> None:
    content = "# Private runtime configuration. Edit this file, then run make up.\n"
    content += "".join(
        f"{key}='" + value.replace("'", "\\'") + "'\n" for key, value in values.items()
    )
    if path.exists() and path.read_text() == content:
        path.chmod(0o600)
        return
    if path.exists():
        backups = ROOT / ".state/backups"
        backups.mkdir(parents=True, exist_ok=True)
        backup = backups / f"{path.name}.{time.time_ns()}.bak"
        backup.write_bytes(path.read_bytes())
        backup.chmod(0o600)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f"{path.name}.", dir=path.parent)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(content)
    os.replace(temporary, path)


def compose_command(env_file: Path) -> list[str]:
    return [
        "docker",
        "compose",
        "--env-file",
        str(env_file),
        *[argument for path in COMPOSE_FILES for argument in ("-f", str(path))],
    ]


def compose_config(env_file: Path) -> dict[str, object]:
    environment = {**os.environ, "HUB_ENV_FILE": str(env_file.resolve())}
    document: object = json.loads(
        capture([*compose_command(env_file), "config", "--format", "json"], environment)
    )
    if not isinstance(document, dict):
        raise TypeError("Docker Compose configuration must be an object")
    return document


def legacy_environment() -> dict[str, str]:
    legacy = ROOT / ".state/cvat.env"
    if not legacy.exists():
        return {}
    compose = read_env(legacy)
    runtime = compose.get("CVAT_HUB_ENV_FILE")
    if not runtime:
        raise ValueError("Legacy .state/cvat.env is missing CVAT_HUB_ENV_FILE")
    return {**read_env(Path(runtime)), **compose}


def existing_nifi_settings() -> dict[str, str]:
    names = capture(
        ["docker", "container", "ls", "-a", "--format", "{{.Names}}"], dict(os.environ)
    ).splitlines()
    if "dataset-hub-nifi-1" not in names:
        return {}
    containers: object = json.loads(
        capture(["docker", "inspect", "dataset-hub-nifi-1"], dict(os.environ))
    )
    if (
        not isinstance(containers, list)
        or len(containers) != 1
        or not isinstance(containers[0], dict)
    ):
        raise TypeError("Docker inspect must return exactly one NiFi container")
    container = containers[0]
    mounts = container.get("Mounts")
    if not isinstance(mounts, list):
        raise TypeError("Docker NiFi container must contain a Mounts list")
    targets = {
        "conf": "CONF",
        "content_repository": "CONTENT",
        "database_repository": "DATABASE",
        "flowfile_repository": "FLOWFILE",
        "provenance_repository": "PROVENANCE",
        "state": "STATE",
        "logs": "LOGS",
        "python_extensions": "PYTHON_EXTENSIONS",
        "nar_extensions": "NAR_EXTENSIONS",
    }
    result: dict[str, str] = {}
    for mount in mounts:
        if not isinstance(mount, dict) or not isinstance(mount.get("Destination"), str):
            raise TypeError("Docker NiFi mount must contain a string Destination")
        suffix = targets.get(Path(mount["Destination"]).name)
        if suffix and mount.get("Type") == "volume":
            name = mount.get("Name")
            if not isinstance(name, str):
                raise TypeError("Docker NiFi volume mount must contain a string Name")
            result[f"HUB_NIFI_{suffix}_VOLUME"] = name
    env = object_field(container, "Config").get("Env")
    if not isinstance(env, list) or any(
        not isinstance(value, str) or "=" not in value for value in env
    ):
        raise TypeError("Docker NiFi Config.Env must contain environment assignments")
    current = dict(value.split("=", 1) for value in env)
    for source, target in (
        ("SINGLE_USER_CREDENTIALS_USERNAME", "NIFI_USERNAME"),
        ("SINGLE_USER_CREDENTIALS_PASSWORD", "NIFI_PASSWORD"),
        ("NIFI_SENSITIVE_PROPS_KEY", "NIFI_SENSITIVE_PROPS_KEY"),
        ("NIFI_WEB_PROXY_HOST", "NIFI_WEB_PROXY_HOST"),
    ):
        if not current.get(source):
            raise ValueError(
                f"Existing NiFi container is missing {source}; provide it before migration"
            )
        result[target] = current[source]
    return result


def setup_environment(env_file: Path) -> None:
    current = read_env(env_file) if env_file.exists() else {}
    legacy = legacy_environment() if not current.get("HUB_RUNTIME_VERSION") else {}
    values = {**read_env(ROOT / ".env.example"), **legacy, **current}
    values.pop("CVAT_HUB_ENV_FILE", None)
    values["HUB_RUNTIME_VERSION"] = "1"
    if legacy:
        inherited = existing_nifi_settings()
        values.update(inherited)
        if not inherited and (
            not values["NIFI_PASSWORD"] or not values["NIFI_SENSITIVE_PROPS_KEY"]
        ):
            raise ValueError(
                "Legacy NiFi container is missing; restore NIFI_PASSWORD and NIFI_SENSITIVE_PROPS_KEY in .env before migration"
            )
        values["CVAT_PUBLIC_URL"] = legacy["CVAT_CSRF_TRUSTED_ORIGINS"].split()[0]
    for key in (
        "CVAT_PROXY_SECRET",
        "INTERNAL_SERVICE_KEY",
        "ADMIN_API_KEY",
        "ADMIN_PASSWORD",
        "HUB_POSTGRES_PASSWORD",
        "NIFI_PASSWORD",
        "NIFI_SENSITIVE_PROPS_KEY",
    ):
        values[key] = values[key] or secrets.token_urlsafe(32)
    if not values["DATABASE_URL"]:
        values["DATABASE_URL"] = (
            f"postgresql://dataset_hub:{quote(values['HUB_POSTGRES_PASSWORD'], safe='')}@postgres:5432/dataset_hub_storage"
        )
    elif legacy:
        values["HUB_POSTGRES_PASSWORD"] = unquote(
            urlsplit(values["DATABASE_URL"]).password or ""
        )
    expected_hash = hashlib.sha256(values["ADMIN_API_KEY"].encode()).hexdigest()
    existing_hash = values["BOOTSTRAP_ADMIN_API_KEY_HASH_HEX"]
    if existing_hash and existing_hash != expected_hash:
        raise ValueError(
            "ADMIN_API_KEY does not match the existing bootstrap administrator hash; provide the existing key before running setup"
        )
    values["BOOTSTRAP_ADMIN_API_KEY_HASH_HEX"] = expected_hash
    public = urlsplit(values["CVAT_PUBLIC_URL"])
    if (
        public.scheme not in {"http", "https"}
        or not public.netloc
        or public.path not in {"", "/"}
        or public.query
        or public.fragment
        or public.username is not None
    ):
        raise ValueError(
            "CVAT_PUBLIC_URL must be an exact HTTP/HTTPS origin without a path"
        )
    values["CVAT_PUBLIC_URL"] = values["CVAT_PUBLIC_URL"].rstrip("/")
    values["CVAT_FORWARDED_PROTO"] = public.scheme
    write_env(env_file, values)
    print(f"Runtime configuration: {env_file} (mode 600)")


def validate_configuration(env_file: Path) -> dict[str, object]:
    if not env_file.exists():
        raise FileNotFoundError(f"Missing {env_file}; run make setup first")
    config = compose_config(env_file)
    server = object_field(object_field(config, "services"), "cvat_server")
    env = environment_field(server)
    missing = [key for key in REQUIRED_SETTINGS if not env.get(key)]
    if missing:
        raise ValueError(
            f"Fill these settings in {env_file}, then rerun make setup: {', '.join(missing)}"
        )
    if env["CVAT_PUBLIC_URL"] not in env["CVAT_CSRF_TRUSTED_ORIGINS"].split():
        raise ValueError(
            "CVAT_CSRF_TRUSTED_ORIGINS must include CVAT_PUBLIC_URL; clear the override to derive it automatically"
        )
    socket = read_env(env_file).get("CVAT_DOCKER_SOCKET", "/var/run/docker.sock")
    if not Path(socket).is_socket():
        raise ValueError(
            f"Docker socket does not exist: {socket}; set CVAT_DOCKER_SOCKET in {env_file}"
        )
    if hashlib.sha256(env["ADMIN_API_KEY"].encode()).hexdigest() != env.get(
        "BOOTSTRAP_ADMIN_API_KEY_HASH_HEX"
    ):
        raise ValueError(
            "ADMIN_API_KEY and BOOTSTRAP_ADMIN_API_KEY_HASH_HEX disagree; run make setup"
        )
    return config


def prepare_resources(config: dict[str, object]) -> None:
    for kind, field in (("network", "networks"), ("volume", "volumes")):
        existing = set(
            capture(
                ["docker", kind, "ls", "--format", "{{.Name}}"], dict(os.environ)
            ).splitlines()
        )
        for definition in object_field(config, field).values():
            if not isinstance(definition, dict) or not definition.get("external"):
                continue
            name = definition.get("name")
            if not isinstance(name, str) or not name:
                raise ValueError(f"External Docker {kind} must have a name")
            if name not in existing:
                capture(["docker", kind, "create", name], dict(os.environ))
                print(f"Created Docker {kind}: {name}")


def doctor(env_file: Path) -> None:
    config = validate_configuration(env_file)
    capture(["docker", "info", "--format", "{{.ServerVersion}}"], dict(os.environ))
    for kind, field in (("network", "networks"), ("volume", "volumes")):
        existing = set(
            capture(
                ["docker", kind, "ls", "--format", "{{.Name}}"], dict(os.environ)
            ).splitlines()
        )
        for definition in object_field(config, field).values():
            if (
                isinstance(definition, dict)
                and definition.get("external")
                and definition.get("name") not in existing
            ):
                raise ValueError(
                    f"Missing external Docker {kind}: {definition.get('name')}; run make setup"
                )
    print(
        f"Docker, Compose, configuration and persistent resources OK; {len(object_field(config, 'services'))} default services"
    )


def bootstrap_admin(env_file: Path) -> None:
    values = read_env(env_file)
    if values.get("CVAT_ACCESS_TOKEN"):
        return
    script = (ROOT / "cvat/hub-infra/bootstrap_admin.py").read_text()
    environment = {**os.environ, "HUB_ENV_FILE": str(env_file.resolve())}
    result = subprocess.run(
        [*compose_command(env_file), "exec", "-T", "cvat_server", "python", "-"],
        input=script,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"Administrator bootstrap failed: status={result.returncode}, response={result.stderr.strip()}"
        )
    response: object = json.loads(result.stdout)
    if (
        not isinstance(response, dict)
        or not isinstance(response.get("token"), str)
        or not response["token"]
    ):
        raise ValueError("Administrator bootstrap did not return a connector token")
    write_env(env_file, {**values, "CVAT_ACCESS_TOKEN": response["token"]})
    subprocess.run(
        [*compose_command(env_file), "up", "-d", "--wait"],
        cwd=ROOT,
        env=environment,
        check=True,
    )
    print(f"Administrator ready; login credentials are stored in {env_file}")


def read_identity(request: Request) -> dict[str, object]:
    for attempt in range(1, 4):
        try:
            with urlopen(request, timeout=10) as response:
                identity: object = json.load(response)
            if not isinstance(identity, dict):
                raise TypeError(
                    f"Identity API must return an object: url={request.full_url}"
                )
            return identity
        except HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            failure = RuntimeError(
                f"Identity check failed: url={request.full_url}, status={error.code}, response={body}; check ADMIN_API_KEY/CVAT_ACCESS_TOKEN in .env"
            )
        except (URLError, TimeoutError) as error:
            failure = RuntimeError(
                f"Identity check failed: url={request.full_url}, response={error}"
            )
        if attempt == 3:
            raise failure
        print(
            f"Identity check retry: url={request.full_url}, attempt={attempt}/3",
            file=sys.stderr,
        )
        time.sleep(attempt)
    raise AssertionError("Identity retries must return or raise")


def health(env_file: Path) -> None:
    values = read_env(env_file)
    url = f"http://127.0.0.1:{values['CVAT_UI_PORT']}/health"
    for attempt in range(1, 13):
        try:
            with urlopen(url, timeout=10) as response:
                if response.status != 200:
                    raise RuntimeError(
                        f"Hub health failed: url={url}, status={response.status}"
                    )
            break
        except (HTTPError, URLError, TimeoutError) as error:
            if attempt == 12:
                raise RuntimeError(
                    f"Hub is not ready: url={url}, response={error}"
                ) from error
            print(
                f"Waiting for Hub HTTP readiness: attempt={attempt}/12", file=sys.stderr
            )
            time.sleep(2)
    request = Request(
        f"http://127.0.0.1:{values['CVAT_UI_PORT']}/v1/me",
        headers={"X-API-Key": values["ADMIN_API_KEY"]},
    )
    identity = read_identity(request)
    if identity.get("is_admin") is not True:
        raise ValueError(
            "Configured ADMIN_API_KEY does not identify an active Hub administrator"
        )
    token = values["CVAT_ACCESS_TOKEN"]
    scheme = "Bearer" if "." in token else "Token"
    connector = read_identity(
        Request(
            f"http://127.0.0.1:{values['CVAT_UI_PORT']}/api/users/self",
            headers={"Authorization": f"{scheme} {token}"},
        )
    )
    if connector.get("is_staff") is not True:
        raise ValueError(
            "CVAT_ACCESS_TOKEN must belong to an active CVAT administrator"
        )
    print(
        f"Hub HTTP, administrator API and CVAT connector OK: {values['CVAT_PUBLIC_URL']}/datasets"
    )


def initialize_ingestion(env_file: Path) -> None:
    script = (ROOT / "cvat/hub-infra/bootstrap_nifi.py").read_text()
    subprocess.run(
        [*compose_command(env_file), "exec", "-T", "cvat_server", "python", "-"],
        input=script,
        text=True,
        cwd=ROOT,
        env={**os.environ, "HUB_ENV_FILE": str(env_file.resolve())},
        check=True,
    )


def run_with_environment(env_file: Path, command: list[str]) -> None:
    config = validate_configuration(env_file)
    env = environment_field(
        object_field(object_field(config, "services"), "cvat_server")
    )
    subprocess.run(
        command,
        cwd=ROOT,
        env={**os.environ, **env, "STORAGE_API_KEY": env["ADMIN_API_KEY"]},
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("setup", "doctor", "admin", "health", "ingest"):
        commands.add_parser(name)
    commands.add_parser("run").add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command == "setup":
        setup_environment(args.env_file)
        prepare_resources(validate_configuration(args.env_file))
        doctor(args.env_file)
    elif args.command == "doctor":
        doctor(args.env_file)
    elif args.command == "admin":
        bootstrap_admin(args.env_file)
    elif args.command == "health":
        health(args.env_file)
    elif args.command == "ingest":
        initialize_ingestion(args.env_file)
    else:
        if not args.arguments:
            parser.error("run requires a command")
        run_with_environment(args.env_file, args.arguments)


if __name__ == "__main__":
    try:
        main()
    except (FileNotFoundError, RuntimeError, TypeError, ValueError) as error:
        print(f"Dataset Hub: {error}", file=sys.stderr)
        raise SystemExit(1) from error
