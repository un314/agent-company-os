#!/usr/bin/env python3
"""
Unit tests for Agent-Company Tier-0 Ops Suite (Python 3.11+, stdlib only).

Covers gate_check.py, git_fleet_status.py, and exchange_housekeeper.py
using isolated temporary directories.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent
if str(SUITE_DIR) not in sys.path:
    sys.path.insert(0, str(SUITE_DIR))

import exchange_housekeeper  # noqa: E402
import gate_check  # noqa: E402
import git_fleet_status  # noqa: E402


def run_cli_capture(main_fn, argv: list[str]) -> tuple[int, str]:
    """Invoke a module's main(argv) and capture stdout + exit code."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = main_fn(argv)
    return rc, buf.getvalue()


class TestGateCheck(unittest.TestCase):
    def test_clean_files_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.py").write_text("print('hello')\n", encoding="utf-8")
            (root / "cfg.json").write_text('{"ok": true}\n', encoding="utf-8")
            (root / "README.md").write_text("# 标题\n\n正文\n", encoding="utf-8")
            (root / "run.ps1").write_bytes(
                b"\xef\xbb\xbf" + "Write-Host '中文脚本'\r\n".encode("utf-8")
            )
            # Placeholder secrets should be skipped
            placeholder_hook = (
                "https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxxxxxxxxxx"
            )
            (root / "template.md").write_text(
                f"pat=ghp_xxxxxxxxxxxx\nhook={placeholder_hook}\nkey=****\n",
                encoding="utf-8",
            )

            rc, out = run_cli_capture(
                gate_check.main, ["--target", str(root), "--json"]
            )
            data = json.loads(out)
            self.assertEqual(rc, 0, msg=out)
            self.assertEqual(data["verdict"], "PASS")
            self.assertEqual(data["finding_count"], 0)
            self.assertEqual(data["files_checked"], 5)

    def test_zero_byte_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "empty.py"
            f.write_bytes(b"")
            rc, out = run_cli_capture(gate_check.main, ["--target", str(f), "--json"])
            data = json.loads(out)
            self.assertEqual(rc, 1)
            self.assertEqual(data["verdict"], "FAIL")
            checks = {item["check"] for item in data["findings"]}
            self.assertIn("non_zero_size", checks)

    def test_py_with_utf8_bom_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "bom.py"
            f.write_bytes(b"\xef\xbb\xbfprint('bom')\n")
            rc, out = run_cli_capture(gate_check.main, ["--target", str(f), "--json"])
            data = json.loads(out)
            self.assertEqual(rc, 1)
            checks = {item["check"] for item in data["findings"]}
            self.assertIn("encoding_utf8_no_bom", checks)

    def test_chinese_ps1_without_bom_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "script.ps1"
            f.write_text("Write-Host '你好世界'\n", encoding="utf-8")
            rc, out = run_cli_capture(gate_check.main, ["--target", str(f), "--json"])
            data = json.loads(out)
            self.assertEqual(rc, 1)
            checks = {item["check"] for item in data["findings"]}
            self.assertIn("encoding_ps1_bom", checks)

    def test_secrets_and_redline_files_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.local.json").write_text('{"a": 1}\n', encoding="utf-8")
            (root / ".env.prod").write_text("FOO=bar\n", encoding="utf-8")
            (root / "my_secret.txt").write_text("abc\n", encoding="utf-8")
            (root / "api_token.json").write_text('{"t": 1}\n', encoding="utf-8")

            fake_pat = "ghp_" + "AbCdEf1234567890"
            fake_hook = (
                "https://open.feishu.cn/open-apis/bot/v2/hook/"
                + "realhook987654321"
            )
            (root / "leak.py").write_text(
                f'PAT = "{fake_pat}"\nHOOK = "{fake_hook}"\n',
                encoding="utf-8",
            )

            rc, out = run_cli_capture(
                gate_check.main, ["--target", str(root), "--json"]
            )
            data = json.loads(out)
            self.assertEqual(rc, 1)
            checks = {item["check"] for item in data["findings"]}
            self.assertIn("secret_filename", checks)
            self.assertIn("secret_github_pat", checks)
            self.assertIn("secret_feishu_webhook", checks)
            self.assertGreaterEqual(data["finding_count"], 6)

    def test_hardcoded_personal_path_fails_unless_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "hardcoded.py"
            bad_path = "C:\\" + "Users\\alice\\projects\\data.txt"
            f.write_text(f'DATA = r"{bad_path}"\n', encoding="utf-8")

            rc_fail, out_fail = run_cli_capture(
                gate_check.main, ["--target", str(f), "--json"]
            )
            data_fail = json.loads(out_fail)
            self.assertEqual(rc_fail, 1)
            checks = {item["check"] for item in data_fail["findings"]}
            self.assertIn("hardcoded_personal_path", checks)

            rc_pass, out_pass = run_cli_capture(
                gate_check.main,
                ["--target", str(f), "--allow-personal-paths", "--json"],
            )
            data_pass = json.loads(out_pass)
            self.assertEqual(rc_pass, 0)
            self.assertEqual(data_pass["verdict"], "PASS")

    def test_cmd_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "ok.py"
            f.write_text("x = 1\n", encoding="utf-8")

            ok_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
            rc_ok, out_ok = run_cli_capture(
                gate_check.main, ["--target", str(f), "--test-cmd", ok_cmd, "--json"]
            )
            data_ok = json.loads(out_ok)
            self.assertEqual(rc_ok, 0)
            self.assertTrue(data_ok["test_cmd"]["passed"])

            bad_cmd = f'"{sys.executable}" -c "import sys; sys.exit(2)"'
            rc_bad, out_bad = run_cli_capture(
                gate_check.main, ["--target", str(f), "--test-cmd", bad_cmd, "--json"]
            )
            data_bad = json.loads(out_bad)
            self.assertEqual(rc_bad, 1)
            self.assertFalse(data_bad["test_cmd"]["passed"])
            checks = {item["check"] for item in data_bad["findings"]}
            self.assertIn("test_cmd", checks)


class TestGitFleetStatus(unittest.TestCase):
    def _init_repo(self, repo_dir: Path, subject: str) -> None:
        repo_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "user.name", "Tier0 Test"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.email", "tier0@example.invalid"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
        )
        (repo_dir / "README.md").write_text("# test\n", encoding="utf-8")
        subprocess.run(
            ["git", "add", "README.md"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "commit", "-m", subject],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
        )

    def test_fleet_counts_and_only_dirty_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean_repo = root / "alpha-clean"
            dirty_repo = root / "beta-dirty"
            self._init_repo(clean_repo, "Initial clean commit")
            self._init_repo(dirty_repo, "Initial dirty commit")

            # Introduce uncommitted file in dirty_repo
            (dirty_repo / "untracked.txt").write_text("pending\n", encoding="utf-8")

            rc_all, out_all = run_cli_capture(
                git_fleet_status.main, ["--roots", str(root), "--json"]
            )
            self.assertEqual(rc_all, 0)
            data_all = json.loads(out_all)
            self.assertEqual(data_all["total_repos"], 2)
            self.assertEqual(data_all["shown_repos"], 2)

            by_name = {r["name"]: r for r in data_all["repos"]}
            self.assertEqual(by_name["alpha-clean"]["status"], "CLEAN")
            self.assertEqual(by_name["alpha-clean"]["dirty_files"], 0)
            self.assertEqual(
                by_name["alpha-clean"]["last_commit_subject"], "Initial clean commit"
            )
            self.assertEqual(by_name["beta-dirty"]["status"], "DIRTY")
            self.assertEqual(by_name["beta-dirty"]["dirty_files"], 1)

            rc_dirty, out_dirty = run_cli_capture(
                git_fleet_status.main,
                ["--roots", str(root), "--only-dirty", "--json"],
            )
            self.assertEqual(rc_dirty, 0)
            data_dirty = json.loads(out_dirty)
            self.assertEqual(data_dirty["total_repos"], 2)
            self.assertEqual(data_dirty["shown_repos"], 1)
            self.assertEqual(data_dirty["repos"][0]["name"], "beta-dirty")


class TestExchangeHousekeeper(unittest.TestCase):
    def test_dry_run_and_apply_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            exchange = base / "exchange"
            archive_dir = base / "archives"
            hand_a = exchange / "workbuddy"
            hand_b = exchange / "trae"
            receipts = exchange / "_已回执"
            hand_a.mkdir(parents=True)
            hand_b.mkdir(parents=True)
            receipts.mkdir(parents=True)

            now = time.time()
            stale_mtime = now - (30 * 3600)  # 30 hours ago
            fresh_mtime = now - (2 * 3600)   # 2 hours ago
            old_receipt_mtime = now - (20 * 86400)  # 20 days ago
            fresh_receipt_mtime = now - (3 * 86400)  # 3 days ago

            # Metadata file must be ignored even if old
            meta_file = exchange / "_模式状态.md"
            meta_file.write_text("status=ok\n", encoding="utf-8")
            os.utime(meta_file, (stale_mtime, stale_mtime))

            stale_ticket = hand_a / "stale_task.md"
            stale_ticket.write_text("old task\n", encoding="utf-8")
            os.utime(stale_ticket, (stale_mtime, stale_mtime))

            fresh_ticket = hand_b / "fresh_task.md"
            fresh_ticket.write_text("new task\n", encoding="utf-8")
            os.utime(fresh_ticket, (fresh_mtime, fresh_mtime))

            old_receipt_1 = receipts / "done_1.md"
            old_receipt_1.write_text("receipt one\n", encoding="utf-8")
            os.utime(old_receipt_1, (old_receipt_mtime, old_receipt_mtime))

            old_receipt_2 = receipts / "sub" / "done_2.md"
            old_receipt_2.parent.mkdir(parents=True)
            old_receipt_2.write_text("receipt two\n", encoding="utf-8")
            os.utime(old_receipt_2, (old_receipt_mtime, old_receipt_mtime))

            fresh_receipt = receipts / "recent_done.md"
            fresh_receipt.write_text("recent receipt\n", encoding="utf-8")
            os.utime(fresh_receipt, (fresh_receipt_mtime, fresh_receipt_mtime))

            expected_ym = datetime.fromtimestamp(old_receipt_mtime).strftime("%Y-%m")
            expected_zip = archive_dir / f"receipts-{expected_ym}.zip"

            # 1. Dry-run must leave everything intact
            rc_dry, out_dry = run_cli_capture(
                exchange_housekeeper.main,
                [
                    "--exchange-dir",
                    str(exchange),
                    "--archive-dir",
                    str(archive_dir),
                    "--stale-hours",
                    "24",
                    "--archive-days",
                    "14",
                    "--json",
                ],
            )
            self.assertEqual(rc_dry, 0)
            dry_data = json.loads(out_dry)
            self.assertEqual(dry_data["mode"], "dry-run")
            self.assertEqual(dry_data["stale_ticket_count"], 1)
            self.assertEqual(dry_data["stale_tickets"][0]["name"], "stale_task.md")
            self.assertEqual(dry_data["archive_candidate_count"], 2)
            self.assertFalse(expected_zip.exists())
            self.assertTrue(old_receipt_1.exists())
            self.assertTrue(old_receipt_2.exists())
            self.assertTrue(fresh_receipt.exists())

            # 2. Apply must pack & verify zip, remove old receipts, keep fresh & hand tickets
            rc_apply, out_apply = run_cli_capture(
                exchange_housekeeper.main,
                [
                    "--exchange-dir",
                    str(exchange),
                    "--archive-dir",
                    str(archive_dir),
                    "--stale-hours",
                    "24",
                    "--archive-days",
                    "14",
                    "--apply",
                    "--json",
                ],
            )
            self.assertEqual(rc_apply, 0)
            apply_data = json.loads(out_apply)
            self.assertEqual(apply_data["mode"], "apply")
            self.assertEqual(apply_data["archived_count"], 2)
            self.assertTrue(expected_zip.exists())
            self.assertFalse(old_receipt_1.exists())
            self.assertFalse(old_receipt_2.exists())
            self.assertTrue(fresh_receipt.exists())
            self.assertTrue(stale_ticket.exists())
            self.assertTrue(fresh_ticket.exists())

            with zipfile.ZipFile(expected_zip, "r") as zf:
                self.assertIsNone(zf.testzip())
                self.assertEqual(set(zf.namelist()), {"done_1.md", "sub/done_2.md"})

            # 3. Safe append when zip already exists
            old_receipt_3 = receipts / "done_3.md"
            old_receipt_3.write_text("receipt three\n", encoding="utf-8")
            os.utime(old_receipt_3, (old_receipt_mtime, old_receipt_mtime))

            rc_append, out_append = run_cli_capture(
                exchange_housekeeper.main,
                [
                    "--exchange-dir",
                    str(exchange),
                    "--archive-dir",
                    str(archive_dir),
                    "--stale-hours",
                    "24",
                    "--archive-days",
                    "14",
                    "--apply",
                    "--json",
                ],
            )
            self.assertEqual(rc_append, 0)
            append_data = json.loads(out_append)
            self.assertEqual(append_data["archived_count"], 1)
            self.assertFalse(old_receipt_3.exists())
            with zipfile.ZipFile(expected_zip, "r") as zf:
                self.assertIsNone(zf.testzip())
                self.assertEqual(
                    set(zf.namelist()),
                    {"done_1.md", "sub/done_2.md", "done_3.md"},
                )


if __name__ == "__main__":
    unittest.main()
