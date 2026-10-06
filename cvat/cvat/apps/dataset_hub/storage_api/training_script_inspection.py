"""Read common Bash path declarations without executing the uploaded script or sourcing its environment."""

import posixpath
import re
import shlex
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from storage_api.training_scripts import ScriptSource, ScriptTrainingRequest

PathKind = Literal["working_directory", "data_root", "model", "output", "environment_file", "virtual_environment", "train_dataset", "val_dataset"]
PathStatus = Literal["declared", "unresolved", "directory", "file", "missing"]
PATH_VARIABLES: dict[str, PathKind] = {"DATA_ROOT": "data_root", "DATA_DIR": "data_root", "MODEL_PATH": "model",
    "OUTPUT_DIR": "output", "VIRTUAL_ENV": "virtual_environment", "ENV_FILE": "environment_file",
    "DOTENV_FILE": "environment_file", "TRAIN_DATASET": "train_dataset", "VAL_DATASET": "val_dataset"}
ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.+)$")
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^{}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")
SCRIPT_DIRECTORY = re.compile(r'^\$\(cd(?: --)? "\$\(dirname(?: --)? "(?:\$\{BASH_SOURCE\[0\]\}|\$0)"\)" && pwd\)$')
PARENT_DIRECTORY = re.compile(r"^\$\(cd(?: --)? (.+) && pwd\)$")
SOURCE = re.compile(r"(?:^|;|&&)\s*(?:source|\.)\s+(\"[^\"]+\"|'[^']+'|[^\s;]+)")


class ScriptInspectionRequest(ScriptSource):
    working_directory: str | None
    data_root: str | None
    environment: dict[str, str]

    @model_validator(mode="after")
    def validate_settings(self) -> "ScriptInspectionRequest":
        ScriptTrainingRequest(filename=self.filename, content=self.content,
            working_directory=self.working_directory if self.working_directory is not None else "/",
            data_root=self.data_root if self.data_root is not None else "/", gpu_devices=[0], environment=self.environment)
        return self


class InspectedPath(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: PathKind
    name: str
    expression: str
    path: str | None
    status: PathStatus
    line: int | None


class ScriptInspection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    working_directory: str
    data_root: str | None
    data_root_valid: bool
    paths: list[InspectedPath]
    notes: list[str]


def expand_value(expression: str, variables: dict[str, str]) -> str | None:
    """Resolve literals, parameter defaults and known dirname/pwd forms; leave other shell programs unresolved."""
    value = expression.strip()
    quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'"
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        if value[0] == "'":
            return value[1:-1]
        value = value[1:-1]
    if SCRIPT_DIRECTORY.fullmatch(value):
        return variables["SCRIPT_DIR"]
    parent = PARENT_DIRECTORY.fullmatch(value)
    if parent:
        directory = expand_value(parent[1], variables)
        return posixpath.normpath(directory) if directory is not None else None
    if "$(" in value or "`" in value:
        return None
    for _ in range(16):
        expanded = VARIABLE.sub(lambda match: (variables.get(match[1] or match[3]) or match[2]) if match[2] is not None else variables.get(match[1] or match[3], match[0]), value)
        if expanded == value:
            break
        value = expanded
    if "$" in value or any(character in value for character in ";|&<>\n\x00"):
        return None
    if quoted:
        return value
    words = shlex.split(value, comments=True)
    return words[0] if len(words) == 1 else None


def absolute_path(value: str | None, cwd: str, home: str) -> str | None:
    if value is None or value == "":
        return None
    if value == "~" or value.startswith("~/"):
        value = home + value[1:]
    path = posixpath.normpath(value if value.startswith("/") else posixpath.join(cwd, value))
    return None if "__SCRIPT_RUN__" in path else path


def inspect_script(body: ScriptInspectionRequest, home: str) -> ScriptInspection:
    base = posixpath.join(home, "Dataset-Hub")
    variables = {"HOME": home, "SCRIPT_DIR": posixpath.join(base, "runs", "__SCRIPT_RUN__"), **body.environment}
    cwd = body.working_directory if body.working_directory is not None else base
    declared_cwd: tuple[str, int] | None = None
    launch_cwd: str | None = None
    declarations: dict[str, tuple[str, str | None, int]] = {}
    sources: list[tuple[str, str | None, int, str | None]] = []
    notes: list[str] = []
    depth = 0
    # ponytail: inspect common declarations only; use a Bash AST if scripts need control-flow-aware previews.
    for number, line in enumerate(body.content.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*(?:fi|done|esac|})\s*(?:;.*)?$", line):
            depth = max(0, depth - 1)
        if re.match(r"^\s*(?:if |for |while |until |case |function |[A-Za-z_][A-Za-z0-9_]*\(\)\s*\{)", line):
            depth += 1
        assignment = ASSIGNMENT.fullmatch(line)
        if assignment:
            name, expression = assignment.groups()
            value = expand_value(expression, variables) if depth == 0 else None
            if depth and name in PATH_VARIABLES:
                notes.append(f"Dòng {number}: {name} phụ thuộc nhánh hoặc hàm trong script; cần kiểm tra khi chạy.")
            if value is None or value == "":
                variables.pop(name, None)
            else:
                variables[name] = value
            declarations[name] = (expression, value, number)
        cd = re.fullmatch(r"\s*cd(?: --)?\s+(.+)", line)
        if cd and depth == 0:
            expanded_cd = expand_value(cd[1], variables)
            directory = absolute_path(expanded_cd, cwd, home)
            if directory is not None:
                cwd = directory
                if expanded_cd is not None and (expanded_cd.startswith("/") or expanded_cd.startswith("~/")):
                    declared_cwd = (cd[1], number)
                    launch_cwd = directory
                else:
                    notes.append(f"Dòng {number}: cd tương đối được thực hiện sau khi vào thư mục làm việc; hãy xác nhận thư mục ban đầu.")
            else:
                notes.append(f"Dòng {number}: chưa xác định được lệnh cd; hãy xác nhận thư mục làm việc.")
        for source in SOURCE.finditer(line):
            expression = source[1]
            sources.append((expression, expand_value(expression, variables), number, cwd if declared_cwd else None))
        conda = re.search(r"(?:^|;|&&)\s*conda activate\s+([^;]+)", line)
        if conda:
            notes.append(f"Dòng {number}: conda activate {conda[1].strip()} được thực hiện bởi script.")
    if body.working_directory is None and declared_cwd is None:
        for name in ("WORK_DIR", "WORKDIR", "REPO_ROOT"):
            if name in variables:
                inferred = absolute_path(variables[name], base, home)
                if inferred is not None:
                    cwd = inferred
                    declared_cwd = (name, declarations[name][2])
                    launch_cwd = inferred
                    notes.append(f"Thư mục làm việc lấy từ {name}; script không có lệnh cd độc lập.")
                    break
    working = body.working_directory if body.working_directory is not None else launch_cwd if launch_cwd is not None else base
    paths = [InspectedPath(kind="working_directory", name="Thư mục làm việc",
        expression="Lựa chọn của bạn" if body.working_directory is not None else declared_cwd[0] if declared_cwd else "Workspace Hub",
        path=working, status="declared", line=declared_cwd[1] if declared_cwd else None)]
    for name, kind in PATH_VARIABLES.items():
        if name not in declarations and name not in body.environment:
            continue
        expression, value, number = declarations.get(name, (name, body.environment.get(name), None))
        path = absolute_path(value, cwd, home)
        paths.append(InspectedPath(kind=kind, name=name, expression=expression, path=path,
            status="declared" if path is not None else "unresolved", line=number))
    for expression, value, number, source_cwd in sources:
        path = absolute_path(value, source_cwd if source_cwd is not None else working, home)
        kind: PathKind = "virtual_environment" if path is not None and path.endswith("/bin/activate") else "environment_file"
        if any(item.path == path and item.kind == kind for item in paths) and path is not None:
            continue
        paths.append(InspectedPath(kind=kind, name="Môi trường Python" if kind == "virtual_environment" else "File môi trường",
            expression=expression, path=path, status="declared" if path is not None else "unresolved", line=number))
    detected = next((item.path for item in paths if item.kind == "data_root"), None)
    data_root = body.data_root if body.data_root is not None else detected
    if body.data_root is not None:
        paths.append(InspectedPath(kind="data_root", name="Data đồng bộ lên Hub", expression="Lựa chọn của bạn",
            path=body.data_root, status="declared", line=None))
    if any(item.kind == "environment_file" for item in paths):
        notes.append("Chỉ kiểm tra đường dẫn file môi trường. Giá trị trong file được script nạp lúc chạy.")
    return ScriptInspection(working_directory=working, data_root=data_root, data_root_valid=False, paths=paths, notes=notes)
