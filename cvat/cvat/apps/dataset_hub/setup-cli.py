"""Build the portable Dataset Hub client without packaging backend services."""

from pathlib import Path

from setuptools import find_packages, setup

SOURCE = Path(__file__).resolve().parent


setup(
    name="dataset-hub-cli",
    version="0.1.4",
    description="Dataset Hub remote upload client",
    packages=find_packages(where=str(SOURCE), include=["storage_client", "storage_client.*", "dataset_hub_tools", "dataset_hub_tools.*"]),
    package_dir={"": str(SOURCE)},
    python_requires=">=3.11",
    install_requires=["pillow>=11,<13", "pydantic>=2.10,<3"],
    entry_points={"console_scripts": [
        "dataset-hub=dataset_hub_tools.update_dataset:main",
        "dataset-hub-register=dataset_hub_tools.register_dataset:main",
    ]},
)
