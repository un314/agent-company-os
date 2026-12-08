#!/usr/bin/env python3
"""Unit tests for register_project.py (stdlib only)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent / "register_project.py"

SAMPLE_README = """# Agent Company & Plugin Vault

[![Self-Test](https://img.shields.io/badge/self--test-13%2F13%20PASS-brightgreen.svg)](#test)

本项目提供一套零外部 Python 依赖、可移植的「三池解耦」编排底座，并配套结构化开源项目索引（`manifest.json`，当前收录 79 个项目）与标准化技能库（`skills/`，当前包含 45 个技能包），用于按成本阶梯调度多模型与本地脚本。

* `company_doctor.ps1`：约 0.4 秒完成 6 项环境体检。

| 路径 | 类型 | 说明 |
| :--- | :--- | :--- |
| `manifest.json` | 索引数据 | 收录 89 个开源项目的结构化清单（上游仓库、类型、分类、本地存放策略与运行方式） |
| `skills/` | 技能资产库 | 45 个标准化 AI 技能包（`SKILL.md` + `scripts/`），兼容 Antigravity 与 Trae |
"""

SAMPLE_STATUS = """# 部署状态（2026-11-25）

| 项 | 说明 |
|---|---|
| 分类索引 | `categories/` 4 类：AI 38、资源 18、生活与科技 15、浏览器引擎 3 |
| 技能备份 | `skills/` 40 个（`my-skills` 内容已并入；本机目录是指向此处的 junction） |
| 清点总数 | 74 个项目，全部登记在 `manifest.json` |

新增 25 条登记；ARIS 91 个、科学库 177 个均不常驻；41 个常驻、23 个按需、3 个归档。
"""


def create_mock_vault(root: Path) -> None:
    """Create a realistic mock plugin-vault structure inside root."""
    manifest = {
        "version": 1,
        "generatedAt": "2026-11-29",
        "root": str(root / "plugins"),
        "plugins": [
            {
                "name": "alpha-tool",
                "dir": "alpha-tool",
                "upstream": "org/alpha-tool",
                "fork": None,
                "commit": "",
                "type": "python",
                "desc": "Existing alpha tool",
                "run": "按需使用 scripts/fetch-project.ps1 -Name alpha-tool 拉取",
                "cat": "AI",
                "local": "按需拉取",
                "storage": "on-demand",
            },
            {
                "name": "beta-tool",
                "dir": "beta-tool",
                "upstream": "org/beta-tool",
                "fork": None,
                "commit": "",
                "type": "node",
                "desc": "Existing beta tool",
                "run": "npm install && npm run dev",
                "cat": "资源",
                "local": "已就位",
                "storage": "resident",
            },
        ],
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text(SAMPLE_README, encoding="utf-8")
    (root / "STATUS.md").write_text(SAMPLE_STATUS, encoding="utf-8")
    (root / "projects").mkdir(parents=True, exist_ok=True)

    skills_dir = root / "skills"
    for name in ("skill-one", "skill-two", "skill-three"):
        d = skills_dir / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(f"# {name}\n", encoding="utf-8")

    # Ignored entries: .system (even with SKILL.md) and folder without SKILL.md
    system_dir = skills_dir / ".system"
    system_dir.mkdir(parents=True, exist_ok=True)
    (system_dir / "SKILL.md").write_text("# system\n", encoding="utf-8")

    incomplete_dir = skills_dir / "not-a-skill"
    incomplete_dir.mkdir(parents=True, exist_ok=True)
    (incomplete_dir / "README.md").write_text("no SKILL.md here\n", encoding="utf-8")


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run register_project.py as a subprocess."""
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


class TestRegisterProject(unittest.TestCase):
    def test_register_with_desc_adds_manifest_and_readme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            create_mock_vault(vault)

            res = run_cli(
                "register",
                "--vault",
                str(vault),
                "--repo",
                "example/gamma-agent",
                "--category",
                "AI",
                "--type",
                "python",
                "--storage",
                "on-demand",
                "--desc",
                "测试新项目描述",
                "--json",
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["action"], "created")
            self.assertEqual(payload["total_projects"], 3)

            manifest_bytes = (vault / "manifest.json").read_bytes()
            self.assertFalse(manifest_bytes.startswith(b"\xef\xbb\xbf"))
            manifest = json.loads(manifest_bytes.decode("utf-8"))
            names = [p["name"] for p in manifest["plugins"]]
            self.assertIn("gamma-agent", names)
            entry = next(p for p in manifest["plugins"] if p["name"] == "gamma-agent")
            self.assertEqual(entry["upstream"], "example/gamma-agent")
            self.assertEqual(entry["cat"], "AI")
            self.assertEqual(entry["type"], "python")
            self.assertEqual(entry["storage"], "on-demand")
            self.assertEqual(entry["local"], "按需拉取")
            self.assertEqual(entry["desc"], "测试新项目描述")

            readme_file = vault / "projects" / "gamma-agent" / "README.md"
            self.assertTrue(readme_file.is_file())
            readme_bytes = readme_file.read_bytes()
            self.assertFalse(readme_bytes.startswith(b"\xef\xbb\xbf"))
            readme_text = readme_bytes.decode("utf-8")
            self.assertIn("# gamma-agent", readme_text)
            self.assertIn("https://github.com/example/gamma-agent", readme_text)
            self.assertIn("分类：AI ｜ 类型：python", readme_text)
            self.assertIn("存放：按需（未下载）", readme_text)
            self.assertIn("用途：测试新项目描述", readme_text)

    def test_duplicate_register_rejects_without_update_and_updates_with_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            create_mock_vault(vault)

            dup_res = run_cli(
                "register",
                "--vault",
                str(vault),
                "--repo",
                "org/alpha-tool",
                "--desc",
                "Should be rejected",
            )
            self.assertNotEqual(dup_res.returncode, 0)
            self.assertIn("already registered", dup_res.stderr.lower())

            manifest_before = json.loads((vault / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest_before["plugins"]), 2)

            upd_res = run_cli(
                "register",
                "--vault",
                str(vault),
                "--repo",
                "org/alpha-tool",
                "--storage",
                "archive",
                "--category",
                "资源",
                "--desc",
                "Updated alpha description",
                "--run",
                "已归档，不再加载",
                "--update",
                "--json",
            )
            self.assertEqual(upd_res.returncode, 0, msg=upd_res.stderr or upd_res.stdout)
            payload = json.loads(upd_res.stdout)
            self.assertEqual(payload["action"], "updated")
            self.assertEqual(payload["total_projects"], 2)

            manifest_after = json.loads((vault / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest_after["plugins"]), 2)
            alpha = next(p for p in manifest_after["plugins"] if p["name"] == "alpha-tool")
            self.assertEqual(alpha["desc"], "Updated alpha description")
            self.assertEqual(alpha["cat"], "资源")
            self.assertEqual(alpha["storage"], "archived")
            self.assertEqual(alpha["local"], "已停用")

            archive_readme = (vault / "projects" / "alpha-tool" / "README.md").read_text(
                encoding="utf-8"
            )
            self.assertIn("存放：已归档（不加载）", archive_readme)
            self.assertIn("用途：Updated alpha description", archive_readme)

    def test_register_dry_run_makes_zero_modifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            create_mock_vault(vault)

            manifest_before = (vault / "manifest.json").read_text(encoding="utf-8")
            readme_before = (vault / "README.md").read_text(encoding="utf-8")
            status_before = (vault / "STATUS.md").read_text(encoding="utf-8")

            res = run_cli(
                "register",
                "--vault",
                str(vault),
                "--repo",
                "example/dry-proj",
                "--desc",
                "Dry run project",
                "--sync-counts",
                "--dry-run",
                "--json",
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["dry_run"])
            self.assertEqual(payload["total_projects"], 3)
            self.assertEqual(payload["sync_counts"]["counts"], {"projects": 3, "skills": 3})

            self.assertEqual((vault / "manifest.json").read_text(encoding="utf-8"), manifest_before)
            self.assertEqual((vault / "README.md").read_text(encoding="utf-8"), readme_before)
            self.assertEqual((vault / "STATUS.md").read_text(encoding="utf-8"), status_before)
            self.assertFalse((vault / "projects" / "dry-proj").exists())

    def test_sync_counts_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            create_mock_vault(vault)

            readme_before = (vault / "README.md").read_text(encoding="utf-8")
            status_before = (vault / "STATUS.md").read_text(encoding="utf-8")

            # Dry-run leaves files untouched
            dry_res = run_cli("sync-counts", "--vault", str(vault), "--dry-run", "--json")
            self.assertEqual(dry_res.returncode, 0, msg=dry_res.stderr or dry_res.stdout)
            dry_payload = json.loads(dry_res.stdout)
            self.assertTrue(dry_payload["dry_run"])
            self.assertEqual(dry_payload["counts"], {"projects": 2, "skills": 3})
            self.assertTrue(dry_payload["files"]["README.md"]["changed"])
            self.assertTrue(dry_payload["files"]["STATUS.md"]["changed"])
            self.assertEqual((vault / "README.md").read_text(encoding="utf-8"), readme_before)
            self.assertEqual((vault / "STATUS.md").read_text(encoding="utf-8"), status_before)

            # Real run updates README.md and STATUS.md accurately (auto-detecting vault from subdir)
            subdir = vault / "projects"
            real_res = run_cli("sync-counts", "--json", cwd=subdir)
            self.assertEqual(real_res.returncode, 0, msg=real_res.stderr or real_res.stdout)
            real_payload = json.loads(real_res.stdout)
            self.assertEqual(real_payload["counts"], {"projects": 2, "skills": 3})
            self.assertEqual(real_payload["files"]["README.md"]["projects_before"], [79, 89])
            self.assertEqual(real_payload["files"]["README.md"]["projects_after"], 2)
            self.assertEqual(real_payload["files"]["README.md"]["skills_before"], [45, 45])
            self.assertEqual(real_payload["files"]["README.md"]["skills_after"], 3)
            self.assertEqual(real_payload["files"]["STATUS.md"]["projects_before"], [74])
            self.assertEqual(real_payload["files"]["STATUS.md"]["projects_after"], 2)
            self.assertEqual(real_payload["files"]["STATUS.md"]["skills_before"], [40])
            self.assertEqual(real_payload["files"]["STATUS.md"]["skills_after"], 3)

            readme_after = (vault / "README.md").read_text(encoding="utf-8")
            self.assertIn("`manifest.json`，当前收录 2 个项目", readme_after)
            self.assertIn("`skills/`，当前包含 3 个技能包", readme_after)
            self.assertIn("收录 2 个开源项目的结构化清单", readme_after)
            self.assertIn("3 个标准化 AI 技能包", readme_after)
            # Unrelated numbers remain untouched
            self.assertIn("13%2F13", readme_after)
            self.assertIn("6 项环境体检", readme_after)

            status_after = (vault / "STATUS.md").read_text(encoding="utf-8")
            self.assertIn("| 技能备份 | `skills/` 3 个", status_after)
            self.assertIn("| 清点总数 | 2 个项目，全部登记在 `manifest.json` |", status_after)
            # Historical / unrelated numbers remain untouched
            self.assertIn("AI 38、资源 18、生活与科技 15、浏览器引擎 3", status_after)
            self.assertIn("ARIS 91 个、科学库 177 个", status_after)
            self.assertIn("41 个常驻、23 个按需、3 个归档", status_after)


if __name__ == "__main__":
    unittest.main()
