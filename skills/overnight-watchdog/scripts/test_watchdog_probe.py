#!/usr/bin/env python3
"""Unit tests for watchdog_probe.py (stdlib unittest, zero side effects)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent / "watchdog_probe.py"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    """Run watchdog_probe.py in a subprocess with UTF-8 decoding."""
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


class WatchdogProbeTests(unittest.TestCase):
    def test_01_baseline_to_progressing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "workspace"
            task_dir.mkdir()
            (task_dir / "item1.txt").write_text("hello", encoding="utf-8")

            r1 = run_cli("probe", "--task-dir", str(task_dir), "--json")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            d1 = json.loads(r1.stdout)
            self.assertEqual(d1["verdict"], "BASELINE_CREATED")
            self.assertEqual(d1["consecutive_stalls"], 0)
            self.assertEqual(d1["snapshot"]["non_empty_files"], 1)

            # Add new non-empty file -> PROGRESSING
            (task_dir / "item2.txt").write_text("world!", encoding="utf-8")
            r2 = run_cli("probe", "--task-dir", str(task_dir), "--json")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            d2 = json.loads(r2.stdout)
            self.assertEqual(d2["verdict"], "PROGRESSING")
            self.assertTrue(d2["progress"])
            self.assertEqual(d2["consecutive_stalls"], 0)
            self.assertEqual(d2["snapshot"]["non_empty_files"], 2)

    def test_02_brief_pause_then_sustained_stall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "workspace"
            task_dir.mkdir()
            (task_dir / "item1.txt").write_text("seed", encoding="utf-8")

            # Baseline
            r1 = run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--json")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(json.loads(r1.stdout)["verdict"], "BASELINE_CREATED")

            # Probe 2: no change -> RETRYING_OBSERVE (1 < 2)
            r2 = run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--json")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            d2 = json.loads(r2.stdout)
            self.assertEqual(d2["verdict"], "RETRYING_OBSERVE")
            self.assertEqual(d2["consecutive_stalls"], 1)

            # Probe 3: still no change -> INTERVENE_SUGGESTED (2 >= 2)
            r3 = run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--json")
            self.assertEqual(r3.returncode, 0, r3.stderr)
            d3 = json.loads(r3.stdout)
            self.assertEqual(d3["verdict"], "INTERVENE_SUGGESTED")
            self.assertEqual(d3["consecutive_stalls"], 2)

    def test_03_repetitive_log_loop_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "workspace"
            task_dir.mkdir()
            log_file = Path(tmp) / "worker.log"
            log_file.write_text(
                "2026-12-09T01:00:00Z Starting worker\n"
                "2026-12-09T01:00:02Z Fetching item_001.pdf\n",
                encoding="utf-8",
            )

            # Baseline with normal short log
            r1 = run_cli(
                "probe",
                "--task-dir",
                str(task_dir),
                "--log-file",
                str(log_file),
                "--json",
            )
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(json.loads(r1.stdout)["verdict"], "BASELINE_CREATED")

            # Append repetitive retry spam with changing timestamps & attempt numbers
            loop_lines = [
                f"2026-12-09T01:01:{i:02d}Z ERROR: upstream 502, retry #{i}, waiting 5s"
                for i in range(1, 16)
            ]
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("\n".join(loop_lines) + "\n")

            r2 = run_cli(
                "probe",
                "--task-dir",
                str(task_dir),
                "--log-file",
                str(log_file),
                "--json",
            )
            self.assertEqual(r2.returncode, 0, r2.stderr)
            d2 = json.loads(r2.stdout)
            self.assertTrue(d2["repetitive_loop"])
            self.assertFalse(d2["progress"])
            self.assertEqual(d2["verdict"], "INTERVENE_SUGGESTED")
            self.assertIsNotNone(d2["log"]["loop_details"])

    def test_04_record_intervention_and_anti_livelock_yield(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "workspace"
            task_dir.mkdir()
            state_file = task_dir / ".watchdog_state.json"

            # Baseline -> stall 1 -> stall 2 (INTERVENE_SUGGESTED)
            run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--max-interventions", "1", "--json")
            run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--max-interventions", "1", "--json")
            r3 = run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--max-interventions", "1", "--json")
            self.assertEqual(json.loads(r3.stdout)["verdict"], "INTERVENE_SUGGESTED")

            # Record intervention -> resets consecutive_stalls to 0
            rec = run_cli(
                "record-intervention",
                "--state",
                str(state_file),
                "--reason",
                "Worker hung on network socket",
                "--killed-pid",
                "43210",
                "--json",
            )
            self.assertEqual(rec.returncode, 0, rec.stderr)
            rec_data = json.loads(rec.stdout)
            self.assertEqual(rec_data["interventions"], 1)
            self.assertEqual(rec_data["consecutive_stalls"], 0)
            self.assertEqual(rec_data["entry"]["killed_pid"], 43210)

            # Next probe gets clean observation window -> RETRYING_OBSERVE
            r4 = run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--max-interventions", "1", "--json")
            d4 = json.loads(r4.stdout)
            self.assertEqual(d4["verdict"], "RETRYING_OBSERVE")
            self.assertEqual(d4["consecutive_stalls"], 1)

            # Subsequent stall hits max_interventions -> YIELD_ANTI_LIVELOCK
            r5 = run_cli("probe", "--task-dir", str(task_dir), "--stall-threshold", "2", "--max-interventions", "1", "--json")
            d5 = json.loads(r5.stdout)
            self.assertEqual(d5["verdict"], "YIELD_ANTI_LIVELOCK")
            self.assertEqual(d5["interventions"], 1)

    def test_05_kill_switch_active(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "workspace"
            task_dir.mkdir()
            (task_dir / "KILL").write_text("stop\n", encoding="utf-8")

            r = run_cli("probe", "--task-dir", str(task_dir), "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads(r.stdout)
            self.assertEqual(d["verdict"], "KILL_SWITCH_ACTIVE")
            self.assertTrue(d["kill_switch_active"])

    def test_06_audit_present_empty_missing_and_out_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "workspace"
            (task_dir / "sub").mkdir(parents=True)
            (task_dir / "a.txt").write_text("ok", encoding="utf-8")
            (task_dir / "sub" / "b.txt").write_text("done", encoding="utf-8")
            (task_dir / "empty.txt").write_bytes(b"")

            manifest = Path(tmp) / "manifest.txt"
            manifest.write_text(
                "# Expected outputs\n"
                "\n"
                "a.txt\n"
                "sub/b.txt\n"
                "empty.txt\n"
                "missing_dir/c.txt\n",
                encoding="utf-8",
            )
            out_file = Path(tmp) / "missing.txt"

            r = run_cli(
                "audit",
                "--task-dir",
                str(task_dir),
                "--manifest",
                str(manifest),
                "--out",
                str(out_file),
                "--json",
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads(r.stdout)
            self.assertEqual(d["total"], 4)
            self.assertEqual(d["present_count"], 2)
            self.assertEqual(d["empty_count"], 1)
            self.assertEqual(d["missing_count"], 1)
            self.assertEqual(d["completion_pct"], 50.0)
            self.assertEqual(d["present"], ["a.txt", "sub/b.txt"])
            self.assertEqual(d["empty"], ["empty.txt"])
            self.assertEqual(d["missing"], ["missing_dir/c.txt"])

            out_text = out_file.read_text(encoding="utf-8")
            self.assertIn("missing_dir/c.txt", out_text)
            self.assertIn("empty.txt", out_text)
            self.assertNotIn("a.txt", out_text)

    def test_07_prompt_generation(self) -> None:
        r = run_cli(
            "prompt",
            "--worker",
            "WorkBuddy",
            "--watchdog",
            "DeepSeek/DSH",
            "--task",
            "批量下载 500 份财报 PDF",
            "--checks",
            "4",
            "--interval-min",
            "90",
            "--task-dir",
            "./reports_ws",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn("WorkBuddy", out)
        self.assertIn("DeepSeek/DSH", out)
        self.assertIn("批量下载 500 份财报 PDF", out)
        self.assertIn("./reports_ws", out)
        self.assertIn("KILL", out)
        self.assertIn("YIELD_ANTI_LIVELOCK", out)
        self.assertIn("missing.txt", out)
        self.assertIn("90", out)


if __name__ == "__main__":
    unittest.main()
