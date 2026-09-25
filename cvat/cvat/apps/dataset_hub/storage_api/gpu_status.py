"""GPU occupancy of the shared training workspace, read with nvidia-smi over Coder."""

from datetime import datetime

from pydantic import BaseModel

GPU_SCRIPT = r"""set -eu
nvidia-smi --query-gpu=index,uuid,name,memory.used,memory.total,utilization.gpu,utilization.memory,temperature.gpu,power.draw,power.limit --format=csv,noheader,nounits
echo '@@apps'
nvidia-smi --query-compute-apps=gpu_uuid,pid,used_memory,process_name --format=csv,noheader,nounits
echo '@@procs'
for p in $(nvidia-smi --query-compute-apps=pid --format=csv,noheader); do
  printf '%s\t%s\t%s\n' "$p" "$(ps -o etimes= -p "$p" 2>/dev/null | tr -d ' ')" "$(readlink "/proc/$p/cwd" 2>/dev/null || true)"
done
echo '@@reserved'
for lock in "$HOME/Dataset-Hub/gpu-locks/"*.lock; do
  [ -f "$lock" ] || continue
  if flock -n "$lock" true; then continue; else code=$?; fi
  [ "$code" -eq 1 ] || exit "$code"
  name=$(basename "$lock" .lock)
  printf '%s\n' "$name"
done
"""

HOME = "/home/jovyan"
# A card may be shared with other processes; it is refused for training only when its VRAM is over 75% used.
MAX_USED_FRACTION = 0.75


class GpuProcess(BaseModel):
    pid: int
    name: str
    memory_mib: int
    uptime_seconds: int | None
    # Workspace is shared by one Coder account; the folder is the only hint of who runs the process.
    folder: str | None


class GpuCard(BaseModel):
    index: int
    uuid: str
    name: str
    memory_used_mib: int
    memory_total_mib: int
    utilization_percent: int | None
    memory_utilization_percent: int | None
    temperature_c: int | None
    power_w: float | None
    power_limit_w: float | None
    processes: list[GpuProcess]
    # Usable for training: VRAM used is at most MAX_USED_FRACTION, whoever else runs on the card.
    free: bool
    reserved: bool = False


class GpuStatus(BaseModel):
    workspace: str
    collected_at: datetime
    gpus: list[GpuCard]
    free_count: int


def _number(value: str) -> float | None:
    """nvidia-smi prints `[N/A]` or `[Not Supported]` for sensors a card lacks."""
    try:
        return float(value)
    except ValueError:
        return None


def _integer(value: str) -> int | None:
    number = _number(value)
    return None if number is None else round(number)


def parse_gpu_status(output: str, workspace: str, collected_at: datetime) -> GpuStatus:
    sections = {"gpus": [], "apps": [], "procs": [], "reserved": []}
    current = "gpus"
    for line in output.splitlines():
        if line in ("@@apps", "@@procs", "@@reserved"):
            current = line[2:]
        elif line.strip():
            sections[current].append(line)
    if not sections["gpus"]:
        raise ValueError("nvidia-smi reported no GPU")
    procs: dict[int, tuple[int | None, str | None]] = {}
    for line in sections["procs"]:
        pid, uptime, cwd = (line.split("\t", 2) + ["", ""])[:3]
        folder = "~" + cwd[len(HOME):] if cwd == HOME or cwd.startswith(HOME + "/") else (cwd or None)
        procs[int(pid)] = (_integer(uptime), folder)
    by_card: dict[str, list[GpuProcess]] = {}
    for line in sections["apps"]:
        # process_name is last so a comma inside it cannot shift the other columns.
        uuid, pid, memory, name = [part.strip() for part in line.split(",", 3)]
        uptime, folder = procs.get(int(pid), (None, None))
        by_card.setdefault(uuid, []).append(GpuProcess(pid=int(pid), name=name,
            memory_mib=_integer(memory) or 0, uptime_seconds=uptime, folder=folder))
    reserved = {int(value) for value in sections["reserved"]}
    cards = []
    for line in sections["gpus"]:
        index, uuid, name, used, total, util, mem_util, temp, power, limit = [part.strip() for part in line.split(",")]
        processes = sorted(by_card.get(uuid, []), key=lambda item: -item.memory_mib)
        used_mib = _integer(used) or 0
        total_mib = _integer(total) or 0
        cards.append(GpuCard(index=int(index), uuid=uuid, name=name, memory_used_mib=used_mib,
            memory_total_mib=total_mib, utilization_percent=_integer(util),
            memory_utilization_percent=_integer(mem_util), temperature_c=_integer(temp),
            power_w=_number(power), power_limit_w=_number(limit), processes=processes,
            free=bool(total_mib) and used_mib <= total_mib * MAX_USED_FRACTION and int(index) not in reserved,
            reserved=int(index) in reserved))
    cards.sort(key=lambda card: card.index)
    return GpuStatus(workspace=workspace, collected_at=collected_at, gpus=cards,
        free_count=sum(card.free for card in cards))
