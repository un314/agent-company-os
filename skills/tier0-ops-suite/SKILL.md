---
name: tier0-ops-suite
description: "Agent-company Tier-0 deterministic ops suite: G2/G3 quality gate pre-check, multi-repo Git fleet status, exchange directory archiver/stale detector, and plugin-vault project registrar & count auto-sync."
---

# Agent-Company Tier-0 运维套件（company-ops）

面向智能体公司日常运维的 **Tier-0（零思考 Token、纯 Python 3.11+ 标准库、Windows PowerShell 5.1 友好）** 确定性脚本集合，用于提交前质量门禁、多仓库 Git 巡检与交换区工单清理归档。

---

## 组件一览

| 脚本 | 职责 | 核心能力 |
| :--- | :--- | :--- |
| `gate_check.py` | G2/G3 质量门禁预检 | 检查文件存在与非空、UTF-8 BOM 合规（`.py/.json/.md` 禁 BOM，含中文 `.ps1` 必带 BOM）、敏感文件与密钥红线扫描、个人硬编码路径拦截、可选 `--test-cmd` 验证 |
| `git_fleet_status.py` | 多仓库 Git 舰队巡检 | 扫描 `--roots`（深度 0~2）下所有 Git 仓库，汇总分支、脏文件数、领先/落后提交、最近提交时间与标题，输出对齐表格或 JSON |
| `exchange_housekeeper.py` | 交换区巡检与回执归档 | 检测各执行手子目录超期滞留工单（`--stale-hours`）；按月打包 `_已回执` 过期文件为 `receipts-YYYY-MM.zip`，校验通过后清理源文件（默认 dry-run） |
| `register_project.py` | 项目台账注册（同套件参考） | 将新建或纳管项目标准化登记至公司项目索引/资产台账 |

---

## 命令速查

### 1. 质量门禁预检（`gate_check.py`）
```powershell
py gate_check.py --target "./my-skill" --test-cmd "py test_suite.py -v" --json
```
- `--target <path>`：待检文件或目录（可重复传入多个）。
- `--test-cmd <cmd>`：可选测试命令，退出码必须为 `0` 才算通过。
- `--allow-personal-paths`：允许代码/模板中出现个人盘符或用户目录路径（默认禁止）。
- 全部通过返回退出码 `0`（`PASS`），任一检查失败返回 `1`（`FAIL`）。

### 2. 多仓库 Git 状态巡检（`git_fleet_status.py`）
```powershell
py git_fleet_status.py --roots "./repos" "./workspace" --only-dirty
```
- `--roots <dir1> [dir2 ...]`：待扫描根目录（自身若含 `.git` 也计入，向下最多 2 层）。
- `--fetch`：巡检前先在各仓库静默执行 `git fetch --quiet`。
- `--only-dirty`：仅显示存在未提交改动或 `ahead/behind > 0` 的仓库。
- `--json`：输出结构化 JSON；状态徽标为 `CLEAN` / `DIRTY` / `AHEAD` / `BEHIND` / `DIVERGED`。

### 3. 交换区巡检与按月归档（`exchange_housekeeper.py`）
默认 **dry-run 预览模式**，仅在显式传入 `--apply` 时才实际压缩并清理源文件：
```powershell
# 1) 预览滞留工单与待归档回执（零改动）
py exchange_housekeeper.py --exchange-dir "./exchange" --stale-hours 24 --archive-days 14

# 2) 执行打包归档（校验 zip 完整性后才删除过期回执）
py exchange_housekeeper.py --exchange-dir "./exchange" --apply --json
```
- `--archive-dir`：归档目录（默认 `<exchange-dir>/../_备份/exchange_archives`）。
- `--receipt-subdir`：回执子目录名（默认 `_已回执`）。
- 扫描滞留工单时自动忽略 `_已回执` 及 `_模式状态.md` 等隐藏/元数据项。

---

## 一键自检命令

运行内置单元测试（基于临时目录，零外部依赖、零副作用）：
```powershell
py test_tier0_ops.py -v
```
