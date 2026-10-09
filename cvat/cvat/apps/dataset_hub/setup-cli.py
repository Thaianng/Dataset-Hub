"""Build the portable Dataset Hub client without packaging backend services."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SOURCE = Path(__file__).resolve().parent
PACKAGE_NAMES = ("storage_client", "dataset_hub_tools")
SETUP_SOURCE = '''from setuptools import find_packages, setup

setup(
    name="dataset-hub-cli",
    version="0.1.14",
    description="Dataset Hub portable upload and download client",
    packages=find_packages(include=["storage_client", "storage_client.*", "dataset_hub_tools", "dataset_hub_tools.*"]),
    python_requires=">=3.11",
    install_requires=["pillow>=11,<13", "pydantic>=2.10,<3"],
    entry_points={"console_scripts": [
        "dataset-hub=dataset_hub_tools.update_dataset:main",
        "dataset-hub-register=dataset_hub_tools.register_dataset:main",
        "dataset-hub-batch=dataset_hub_tools.batch_upload:main",
    ]},
)
'''


def _absolute_dist_args(arguments: list[str], working_directory: Path) -> list[str]:
    result = list(arguments)
    for index, argument in enumerate(result[:-1]):
        if argument == "--dist-dir":
            result[index + 1] = str((working_directory / result[index + 1]).resolve())
    return result


def main(arguments: list[str]) -> int:
    command_arguments = _absolute_dist_args(arguments, Path.cwd())
    with tempfile.TemporaryDirectory(prefix="dataset-hub-cli-build-") as temporary_directory:
        build_root = Path(temporary_directory)
        for package_name in PACKAGE_NAMES:
            shutil.copytree(SOURCE / package_name, build_root / package_name)
        (build_root / "setup.py").write_text(SETUP_SOURCE, encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, "setup.py", *command_arguments],
            cwd=build_root,
            check=False,
        )
        return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
