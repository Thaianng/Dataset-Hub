#!/usr/bin/env bash
set -euo pipefail

theme_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
output_dir="${theme_root}/dist"
output_file="${output_dir}/dataset-hub-keycloak-theme.jar"

mkdir -p "${output_dir}"
python3 - "${theme_root}" "${output_file}" <<'PY'
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile

theme_root = Path(sys.argv[1])
output_file = Path(sys.argv[2])
source_roots = (theme_root / "META-INF", theme_root / "theme")

with ZipFile(output_file, "w", compression=ZIP_DEFLATED) as archive:
    for source_root in source_roots:
        for source_path in sorted(source_root.rglob("*")):
            if source_path.is_file():
                archive.write(source_path, source_path.relative_to(theme_root))
PY

printf '%s\n' "${output_file}"
