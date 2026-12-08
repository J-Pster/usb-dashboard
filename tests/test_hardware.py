"""Unit tests for native Linux hardware collectors."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from usb_dashboard.collectors.hardware import (
    discover_hwmon_sensors,
    parse_nvidia_smi_line,
    parse_proc_stat_cpu,
    pick_cpu_temperature,
    read_meminfo,
)


class HardwareCollectorTests(unittest.TestCase):
    def test_parse_proc_stat_cpu(self) -> None:
        parsed = parse_proc_stat_cpu("cpu  100 20 30 400 50 0 10 0 0 0")
        self.assertEqual(parsed, (450, 610))
        self.assertIsNone(parse_proc_stat_cpu("cpu0 1 2 3 4"))
        self.assertIsNone(parse_proc_stat_cpu("invalid"))

    def test_read_meminfo_uses_available(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "meminfo"
            p.write_text(
                "MemTotal:       16000000 kB\n"
                "MemFree:         2000000 kB\n"
                "MemAvailable:    8000000 kB\n",
                encoding="utf-8",
            )
            mem = read_meminfo(p)
            self.assertEqual(mem["totalBytes"], 16000000 * 1024)
            self.assertEqual(mem["usedBytes"], 8000000 * 1024)
            self.assertEqual(mem["percent"], 50.0)

    def test_discover_hwmon_and_pick_cpu_temp(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            k10 = root / "hwmon0"
            k10.mkdir()
            (k10 / "name").write_text("k10temp\n", encoding="utf-8")
            (k10 / "temp1_label").write_text("Tctl\n", encoding="utf-8")
            (k10 / "temp1_input").write_text("45200\n", encoding="utf-8")
            (k10 / "temp3_label").write_text("Tccd1\n", encoding="utf-8")
            (k10 / "temp3_input").write_text("41000\n", encoding="utf-8")

            nvme = root / "hwmon1"
            nvme.mkdir()
            (nvme / "name").write_text("nvme\n", encoding="utf-8")
            (nvme / "temp1_label").write_text("Composite\n", encoding="utf-8")
            (nvme / "temp1_input").write_text("34000\n", encoding="utf-8")
            (nvme / "temp3_label").write_text("Sensor 2\n", encoding="utf-8")
            (nvme / "temp3_input").write_text("72000\n", encoding="utf-8")

            sensors = discover_hwmon_sensors(root)
            self.assertEqual(len(sensors), 4)
            self.assertEqual(pick_cpu_temperature(sensors), 45.2)

            by_id = {s.sensor_id: s for s in sensors}
            self.assertTrue(by_id["hwmon:k10temp:Tctl"].default_selected)
            self.assertFalse(by_id["hwmon:k10temp:Tccd1"].default_selected)
            self.assertTrue(by_id["hwmon:nvme:Composite"].default_selected)
            self.assertFalse(by_id["hwmon:nvme:Sensor 2"].default_selected)

    def test_parse_nvidia_smi_line(self) -> None:
        gpu = parse_nvidia_smi_line("NVIDIA GeForce RTX 4070 SUPER, 48, 2048, 12288, 52")
        self.assertIsNotNone(gpu)
        assert gpu is not None
        self.assertTrue(gpu["available"])
        self.assertEqual(gpu["percent"], 48.0)
        self.assertEqual(gpu["memUsedBytes"], 2048 * 1024 * 1024)
        self.assertEqual(gpu["memTotalBytes"], 12288 * 1024 * 1024)
        self.assertEqual(gpu["temperature"], 52.0)


if __name__ == "__main__":
    unittest.main()
