#!/usr/bin/env bash
# Chạy trong workspace Coder. Mọi thứ của Training nằm trong một thư mục:
#   ~/Dataset-Hub/ms-swift     mã nguồn ms-swift, ghim theo tag
#   ~/Dataset-Hub/.venv        torch + ms-swift cài editable (-e ./ms-swift)
#   ~/Dataset-Hub/.cli-venv    Dataset Hub CLI, do job chuẩn bị dữ liệu tự cài
#   ~/Dataset-Hub/runs/<plan>  dữ liệu và kết quả từng lượt
# Chạy lại an toàn: chỉ clone/tạo venv khi chưa có, rồi cài lại đúng phiên bản ghim.
set -euo pipefail

ROOT="${DATASET_HUB_TRAINING_ROOT:-$HOME/Dataset-Hub}"
SWIFT_REF="${MS_SWIFT_REF:-v4.2.3}"
cd "$ROOT"
mkdir -p runs

if [ ! -d ms-swift/.git ]; then
  git clone --quiet https://github.com/modelscope/ms-swift.git ms-swift
fi
git -C ms-swift fetch --quiet --tags
git -C ms-swift -c advice.detachedHead=false checkout --quiet "$SWIFT_REF"

[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install --quiet --disable-pip-version-check --upgrade pip
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt -e ./ms-swift
.venv/bin/python -m pip check
.venv/bin/python -m pip freeze > installed.txt
.venv/bin/python - <<'PY'
import pathlib, torch, swift
from swift.arguments import SftArguments  # noqa: F401  fails fast when the install is incomplete
source = pathlib.Path(swift.__file__).resolve()
assert "Dataset-Hub/ms-swift" in str(source), f"swift is not the editable checkout: {source}"
print("MS-Swift ready", swift.__version__, "from", source.parent,
      "| torch", torch.__version__, "CUDA", torch.cuda.is_available(), "GPUs", torch.cuda.device_count())
PY
