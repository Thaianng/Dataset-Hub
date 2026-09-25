"""nvidia-smi output captured from the shared H200 workspace must map to card occupancy."""

from datetime import UTC, datetime

import pytest

from storage_api.gpu_status import parse_gpu_status

NOW = datetime(2026, 9, 24, tzinfo=UTC)
CAPTURED = (
    "0, GPU-a, NVIDIA H200, 60909, 143771, 0, 0, 37, 124.47, 700.00\n"
    "1, GPU-b, NVIDIA H200, 138609, 143771, 0, 0, 34, 116.43, 700.00\n"
    "@@apps\n"
    "GPU-a, 4038347, 59260, vLLM-Omni::DiffusionWorker\n"
    "GPU-a, 3794514, 1634, /opt/conda/bin/python3.13\n"
    "GPU-b, 1103133, 105934, VLLM::EngineCore\n"
    "@@procs\n"
    "4038347\t81395\t/home/jovyan\n"
    "3794514\t36602\t/home/jovyan/scratch/lamlvh/vopec chatbot\n"
    "1103133\t\t\n"
)


def test_busy_cards_list_their_processes() -> None:
    status = parse_gpu_status(CAPTURED, "idp-lab/frontier", NOW)
    # 60909/143771 = 42% is still usable despite its processes; 138609/143771 = 96% is not.
    assert [card.free for card in status.gpus] == [True, False]
    assert status.free_count == 1
    first, second = status.gpus
    assert [p.pid for p in first.processes] == [4038347, 3794514]
    assert first.processes[0].folder == "~"
    assert first.processes[1].folder == "~/scratch/lamlvh/vopec chatbot"
    assert second.processes[0].uptime_seconds is None and second.processes[0].folder is None
    assert first.power_w == pytest.approx(124.47)


def test_card_is_usable_up_to_75_percent_vram() -> None:
    output = ("0, GPU-a, NVIDIA H200, 4, 143771, 0, 0, 30, [N/A], [N/A]\n"
              "1, GPU-b, NVIDIA H200, 107828, 143771, 0, 0, 30, 90, 700\n"
              "2, GPU-c, NVIDIA H200, 107829, 143771, 0, 0, 30, 90, 700\n@@apps\n@@procs\n")
    status = parse_gpu_status(output, "idp-lab/frontier", NOW)
    assert [card.free for card in status.gpus] == [True, True, False]
    assert status.free_count == 2
    assert status.gpus[0].power_w is None


def test_process_name_with_comma_keeps_columns() -> None:
    output = "0, GPU-a, NVIDIA H200, 9000, 143771, 5, 1, 30, 90, 700\n@@apps\nGPU-a, 7, 9000, python train.py --a=1,2\n@@procs\n"
    card = parse_gpu_status(output, "w", NOW).gpus[0]
    assert card.processes[0].name == "python train.py --a=1,2" and card.processes[0].memory_mib == 9000


def test_empty_output_is_rejected() -> None:
    with pytest.raises(ValueError):
        parse_gpu_status("", "w", NOW)


def test_hub_reserved_gpu_is_not_available_even_with_free_memory() -> None:
    status = parse_gpu_status(CAPTURED + '@@reserved\n0\n', 'idp-lab/frontier', NOW)
    assert status.free_count == 0
    assert status.gpus[0].reserved and not status.gpus[0].free
