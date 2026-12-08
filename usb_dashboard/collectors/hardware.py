"""100% native Linux hardware collector (/proc/stat, /proc/meminfo, hwmon, NVIDIA/AMD GPU)."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CPU_TEMP_DRIVERS = ("k10temp", "zenpower", "coretemp", "cpu_thermal", "acpitz")
CPU_PREFERRED_LABELS = ("tctl", "tdie", "package id 0", "tccd1", "core 0")
DEFAULT_EXCLUDED_LABEL_SUBSTRINGS = ("sensor 2", "sensor 3", "ambient")


@dataclass(frozen=True)
class DiscoveredSensor:
    sensor_id: str
    driver: str
    label: str
    friendly_name: str
    temp_c: float | None
    default_selected: bool


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def parse_proc_stat_cpu(line: str) -> tuple[int, int] | None:
    """Return (idle_ticks, total_ticks) from the aggregate `cpu ...` line in /proc/stat."""
    parts = line.strip().split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    try:
        vals = [int(p) for p in parts[1:]]
    except ValueError:
        return None
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    total = sum(vals)
    return idle, total


def read_meminfo(path: Path = Path("/proc/meminfo")) -> dict[str, Any]:
    """Read RAM usage directly from /proc/meminfo (matches btop/htop: Total - Available)."""
    raw = _read_text(path)
    if not raw:
        return {"usedBytes": None, "totalBytes": None, "percent": None}

    values_kb: dict[str, int] = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        fields = rest.strip().split()
        if not fields:
            continue
        try:
            values_kb[key.strip()] = int(fields[0])
        except ValueError:
            continue

    total_kb = values_kb.get("MemTotal")
    if not total_kb or total_kb <= 0:
        return {"usedBytes": None, "totalBytes": None, "percent": None}

    avail_kb = values_kb.get("MemAvailable")
    if avail_kb is None:
        free_kb = values_kb.get("MemFree", 0)
        buffers_kb = values_kb.get("Buffers", 0)
        cached_kb = values_kb.get("Cached", 0)
        avail_kb = free_kb + buffers_kb + cached_kb

    used_kb = max(0, total_kb - avail_kb)
    total_bytes = total_kb * 1024
    used_bytes = used_kb * 1024
    percent = round((used_bytes / total_bytes) * 100.0, 1)
    return {"usedBytes": used_bytes, "totalBytes": total_bytes, "percent": percent}


def discover_hwmon_sensors(hwmon_root: Path = Path("/sys/class/hwmon")) -> list[DiscoveredSensor]:
    """Discover all Linux hwmon temperature sensors with stable IDs and current °C readings."""
    if not hwmon_root.is_dir():
        return []

    sensors: list[DiscoveredSensor] = []
    driver_counts: dict[str, int] = {}

    for hwmon_dir in sorted(hwmon_root.iterdir(), key=lambda p: p.name):
        driver = _read_text(hwmon_dir / "name")
        if not driver:
            continue
        idx = driver_counts.get(driver, 0)
        driver_counts[driver] = idx + 1
        driver_tag = f"{driver}{idx}" if idx > 0 else driver

        for temp_input in sorted(hwmon_dir.glob("temp*_input")):
            stem = temp_input.name[: -len("_input")]
            raw_val = _read_text(temp_input)
            temp_c: float | None = None
            if raw_val is not None:
                try:
                    millic = int(raw_val)
                    if -20_000 < millic < 160_000:
                        temp_c = round(millic / 1000.0, 1)
                except ValueError:
                    temp_c = None

            label = _read_text(hwmon_dir / f"{stem}_label") or stem
            sensor_id = f"hwmon:{driver_tag}:{label}"
            friendly = _friendly_sensor_name(driver, idx, label)
            default_sel = _is_default_sensor(driver, label)

            sensors.append(
                DiscoveredSensor(
                    sensor_id=sensor_id,
                    driver=driver,
                    label=label,
                    friendly_name=friendly,
                    temp_c=temp_c,
                    default_selected=default_sel,
                )
            )

    return sensors


def _friendly_sensor_name(driver: str, idx: int, label: str) -> str:
    d = driver.lower()
    if d in ("k10temp", "zenpower"):
        return f"CPU ({label})"
    if d == "coretemp":
        return f"CPU ({label})"
    if d == "nvme":
        return f"SSD NVMe {idx + 1} ({label})"
    if d.startswith("iwlwifi"):
        return f"Wi-Fi ({label})"
    if d == "amdgpu":
        return f"GPU AMD ({label})"
    if d.startswith(("nct", "it87", "asus", "gigabyte", "corsair")):
        return f"Placa-mãe · {driver} ({label})"
    return f"{driver} ({label})"


def _is_default_sensor(driver: str, label: str) -> bool:
    d = driver.lower()
    l = label.lower()
    if any(excl in l for excl in DEFAULT_EXCLUDED_LABEL_SUBSTRINGS):
        return False
    if d in ("k10temp", "zenpower"):
        return l in ("tctl", "tdie")
    if d == "coretemp":
        return "package" in l
    if d == "nvme":
        return "composite" in l or l == "temp1"
    if d.startswith(("nct", "it87", "asus", "gigabyte", "amdgpu")):
        return True
    return False


def pick_cpu_temperature(sensors: list[DiscoveredSensor]) -> float | None:
    """Pick the most accurate CPU package/Tctl temperature from discovered hwmon sensors."""
    cpu_candidates = [s for s in sensors if s.driver.lower() in CPU_TEMP_DRIVERS and s.temp_c is not None]
    if not cpu_candidates:
        return None
    for preferred in CPU_PREFERRED_LABELS:
        for sensor in cpu_candidates:
            if sensor.label.lower() == preferred:
                return sensor.temp_c
    return cpu_candidates[0].temp_c


def parse_nvidia_smi_line(line: str) -> dict[str, Any] | None:
    """Parse `name, utilization.gpu, memory.used, memory.total, temperature.gpu`."""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 5:
        return None
    name = parts[0]

    def to_float(raw: str) -> float | None:
        try:
            return float(raw)
        except ValueError:
            return None

    util = to_float(parts[1])
    mem_used_mib = to_float(parts[2])
    mem_total_mib = to_float(parts[3])
    temp = to_float(parts[4])

    return {
        "available": True,
        "name": name,
        "percent": round(util, 1) if util is not None else None,
        "memUsedBytes": int(mem_used_mib * 1024 * 1024) if mem_used_mib is not None else None,
        "memTotalBytes": int(mem_total_mib * 1024 * 1024) if mem_total_mib is not None else None,
        "temperature": round(temp, 1) if temp is not None else None,
    }


def read_nvidia_gpu() -> dict[str, Any] | None:
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except FileNotFoundError:
        return None
    except subprocess.SubprocessError:
        return None

    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        if line.strip():
            parsed = parse_nvidia_smi_line(line.strip())
            if parsed is not None:
                return parsed
    return None


def read_amd_gpu(drm_root: Path = Path("/sys/class/drm")) -> dict[str, Any] | None:
    """Fallback native sysfs reader for AMD GPUs (amdgpu driver)."""
    if not drm_root.is_dir():
        return None
    for card in sorted(drm_root.glob("card[0-9]*")):
        dev = card / "device"
        busy_path = dev / "gpu_busy_percent"
        if not busy_path.is_file():
            continue
        busy = _read_text(busy_path)
        vram_used = _read_text(dev / "mem_info_vram_used")
        vram_total = _read_text(dev / "mem_info_vram_total")
        temp_c: float | None = None
        hwmon_parent = dev / "hwmon"
        if hwmon_parent.is_dir():
            for h in sorted(hwmon_parent.glob("hwmon*")):
                raw_t = _read_text(h / "temp1_input")
                if raw_t:
                    try:
                        temp_c = round(int(raw_t) / 1000.0, 1)
                        break
                    except ValueError:
                        pass
        try:
            return {
                "available": True,
                "name": "AMD GPU",
                "percent": round(float(busy), 1) if busy else None,
                "memUsedBytes": int(vram_used) if vram_used else None,
                "memTotalBytes": int(vram_total) if vram_total else None,
                "temperature": temp_c,
            }
        except ValueError:
            continue
    return None


def discover_all_temperature_sensors() -> list[DiscoveredSensor]:
    """Return all hwmon sensors plus NVIDIA GPU temperature if present (for Settings UI)."""
    sensors = discover_hwmon_sensors()
    gpu = read_nvidia_gpu()
    if gpu and gpu.get("available") and gpu.get("temperature") is not None:
        gpu_name = gpu.get("name") or "NVIDIA"
        sensors.insert(
            0,
            DiscoveredSensor(
                sensor_id="gpu:nvidia:0",
                driver="nvidia",
                label="GPU",
                friendly_name=f"GPU ({gpu_name})",
                temp_c=float(gpu["temperature"]),
                default_selected=True,
            ),
        )
    return sensors


class HardwareCollector:
    """Native Linux hardware collector for CPU, RAM, GPU/VRAM, and Temperatures."""

    id = "hardware"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg
        self._prev_cpu: tuple[int, int] | None = None
        self._prime_cpu()

    def update_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg

    @property
    def interval_sec(self) -> float:
        return max(1.0, float(self._cfg.get("hardware", {}).get("interval_sec", 2)))

    def _prime_cpu(self) -> None:
        first = _read_text(Path("/proc/stat"))
        if first:
            self._prev_cpu = parse_proc_stat_cpu(first.splitlines()[0])

    def _read_cpu_percent(self) -> float | None:
        raw = _read_text(Path("/proc/stat"))
        if not raw:
            return None
        current = parse_proc_stat_cpu(raw.splitlines()[0])
        if current is None:
            return None
        prev = self._prev_cpu
        self._prev_cpu = current
        if prev is None:
            return 0.0
        idle_delta = current[0] - prev[0]
        total_delta = current[1] - prev[1]
        if total_delta <= 0:
            return 0.0
        usage = (1.0 - (idle_delta / total_delta)) * 100.0
        return round(max(0.0, min(100.0, usage)), 1)

    def collect(self) -> dict[str, Any]:
        hwmon_sensors = discover_hwmon_sensors()
        cpu_pct = self._read_cpu_percent()
        cpu_temp = pick_cpu_temperature(hwmon_sensors)
        memory = read_meminfo()

        gpu = read_nvidia_gpu() or read_amd_gpu()
        if gpu is None:
            gpu = {"available": False, "reason": "nenhuma GPU NVIDIA/AMD detectada"}

        # Aggregate temperature across selected (or sensible default) sensors
        selected_ids = list(self._cfg.get("hardware", {}).get("temperature_sensors") or [])
        all_temps: dict[str, tuple[float, bool]] = {}
        for sensor in hwmon_sensors:
            if sensor.temp_c is not None:
                all_temps[sensor.sensor_id] = (sensor.temp_c, sensor.default_selected)
        if gpu.get("available") and gpu.get("temperature") is not None:
            all_temps["gpu:nvidia:0"] = (float(gpu["temperature"]), True)

        if selected_ids:
            chosen = [all_temps[sid][0] for sid in selected_ids if sid in all_temps]
        else:
            chosen = [val for val, is_def in all_temps.values() if is_def]
            if not chosen:
                chosen = [val for val, _ in all_temps.values()]

        if chosen:
            temperature: dict[str, Any] = {
                "available": True,
                "average": round(sum(chosen) / len(chosen), 1),
                "max": round(max(chosen), 1),
                "sensorCount": len(chosen),
            }
        else:
            temperature = {
                "available": False,
                "reason": "nenhum sensor hwmon disponivel",
                "average": None,
                "max": None,
                "sensorCount": 0,
            }

        return {
            "cpu": {
                "percent": cpu_pct,
                "cores": os.cpu_count(),
                "temperature": cpu_temp,
            },
            "memory": memory,
            "gpu": gpu,
            "temperature": temperature,
        }
