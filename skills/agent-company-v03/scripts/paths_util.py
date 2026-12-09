#!/usr/bin/env python3
"""Shared portable path resolution for the personal agent company toolkit.

Resolution rules (pure standard library, UTF-8 without BOM):
  - Company root: environment variable ``AGENT_COMPANY_HOME`` first; otherwise
    three levels above this file (08_机房/工具/v0.3/paths_util.py -> company root).
  - User home: ``Path.home()`` (never hardcode a username such as C:\\Users\\...).
  - Config paths: relative values (e.g. ``_交换区/Trae-工程``) are resolved
    against ``COMPANY_HOME``; absolute values stay backwards compatible.
  - plugin-vault: environment variable ``PLUGIN_VAULT_HOME`` first, then the
    ``plugin_vault_dir`` field in the company config (if configured), then
    auto-detection when this file lives inside a ``plugin-vault`` tree, and
    finally ``None`` (not configured, callers must degrade gracefully).

All v0.3 scripts import this module so the whole toolkit can be relocated to
any directory without editing source code.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# Directory that holds this module (i.e. 08_机房/工具/v0.3).
TOOL_DIR = Path(__file__).resolve().parent


def _resolve_company_home() -> Path:
    env = os.environ.get("AGENT_COMPANY_HOME", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    # v0.3 -> 工具 -> 08_机房 -> company root
    return TOOL_DIR.parents[2]


COMPANY_HOME = _resolve_company_home()
CONFIG_DIR = COMPANY_HOME / "08_机房" / "配置"
LOCAL_CONFIG_PATH = CONFIG_DIR / "company_config.local.json"
TEMPLATE_CONFIG_PATH = CONFIG_DIR / "company_config.template.json"
USER_HOME = Path.home()

# Common data locations shared across scripts.
LEDGER_PATH = COMPANY_HOME / "_同步" / "tasks_v03.json"
TASK_BOARD_PATH = COMPANY_HOME / "04_工作面" / "v0.3_任务总看板.md"
HAND_BOARD_PATH = COMPANY_HOME / "03_手" / "当前手开关状态看板.md"
BRAIN_BOARD_PATH = COMPANY_HOME / "02_主脑" / "当前大脑与渠道状态看板.md"
EXCHANGE_DIR = COMPANY_HOME / "_交换区"
DISPATCH_QUEUE_DIR = EXCHANGE_DIR / "Antigravity-待接单"


def resolve_company_path(raw_path: str | os.PathLike[str] | None) -> Path:
    """Resolve a config path value against ``COMPANY_HOME``.

    Relative values such as ``_交换区/Trae-工程`` are joined under the company
    root; absolute values are returned unchanged for backwards compatibility.
    Empty / ``None`` resolves to the company root itself.
    """
    if raw_path is None:
        return COMPANY_HOME
    text = str(raw_path).strip()
    if not text:
        return COMPANY_HOME
    candidate = Path(text).expanduser()
    if candidate.is_absolute():
        return candidate
    return (COMPANY_HOME / candidate).resolve()


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    """Load a company config JSON object, preferring local over template."""
    if path is not None:
        candidate = Path(path)
    elif LOCAL_CONFIG_PATH.exists():
        candidate = LOCAL_CONFIG_PATH
    else:
        candidate = TEMPLATE_CONFIG_PATH
    if not candidate.exists():
        return {}
    try:
        data = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def resolve_default_config() -> Path:
    """Return the local config when present, otherwise the template."""
    return LOCAL_CONFIG_PATH if LOCAL_CONFIG_PATH.exists() else TEMPLATE_CONFIG_PATH


def _detect_plugin_vault_from_location() -> Path | None:
    """Return the agent-company-os / plugin-vault root when running inside one."""
    parts = TOOL_DIR.parts
    for index in range(len(parts) - 1, -1, -1):
        if parts[index].lower() in ("agent-company-os", "plugin-vault"):
            return Path(*parts[: index + 1])
    return None


def plugin_vault_home(config_path: Path | str | None = None) -> Path | None:
    """Resolve the plugin-vault root: env -> config -> auto-detect -> None."""
    env = os.environ.get("PLUGIN_VAULT_HOME", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    configured = str(load_config(config_path).get("plugin_vault_dir", "") or "").strip()
    if configured:
        return resolve_company_path(configured)
    return _detect_plugin_vault_from_location()


PLUGIN_VAULT_HOME = plugin_vault_home()
