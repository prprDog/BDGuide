"""本地缓存与配置读写。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Optional

from .model import SCHEMA_VERSION, Guide


def _resolve_project_root() -> Path:
    """源码运行时为项目根目录；打包成 exe 后为 exe 所在目录（data/ 放在 exe 旁边）。

    若 exe 所在目录不可写（例如装在 Program Files），退回到 %LOCALAPPDATA%\\BD2Guide。
    """
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
        try:
            (base / "data").mkdir(exist_ok=True)
            probe = base / "data" / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return base
        except Exception:
            fallback = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "BD2Guide"
            try:
                fallback.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            return fallback
    return Path(__file__).resolve().parent.parent


PROJECT_ROOT = _resolve_project_root()
DATA_DIR = PROJECT_ROOT / "data"
CACHE_FILE = DATA_DIR / "guide_cache.json"
RAW_FILE = DATA_DIR / "guide_raw.json"
ALIASES_FILE = DATA_DIR / "aliases.json"
ROLES_CACHE_FILE = DATA_DIR / "roles_cache.json"
ICONS_DIR = DATA_DIR / "icons"
SAMPLES_DIR = PROJECT_ROOT / "samples"

DEFAULT_ALIASES: dict[str, Any] = {
    "_comment": "角色别名映射（可手动补充）。global 对所有关卡生效，stages 下的键是关卡号字符串。",
    "global": {
        "威廉": "威廉明娜",
        "莱维娅": "莱维亚",
        "兔女郎大公主": "达丽安",
        "摩托": "卢班希亚",
        "白雪公主": "班塔纳",
    },
    "stages": {},
}


def _ensure_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_guide() -> Optional[Guide]:
    if not CACHE_FILE.exists():
        return None
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        if int(data.get("schema", 1)) < SCHEMA_VERSION:
            return None  # 旧版缓存（缺少图标 URL 等字段），触发重新抓取
        guide = Guide.from_dict(data)
        if not guide.stages:
            return None
        return guide
    except Exception:
        return None


def save_guide(guide: Guide) -> None:
    _ensure_dir()
    CACHE_FILE.write_text(
        json.dumps(guide.to_dict(), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


def save_raw(raw: dict[str, Any]) -> None:
    _ensure_dir()
    RAW_FILE.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


def load_aliases() -> dict[str, Any]:
    if not ALIASES_FILE.exists():
        try:
            _ensure_dir()
            ALIASES_FILE.write_text(
                json.dumps(DEFAULT_ALIASES, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass
        return dict(DEFAULT_ALIASES)
    try:
        data = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            merged = {"global": {}, "stages": {}}
            merged.update(data)
            return merged
    except Exception:
        pass
    return dict(DEFAULT_ALIASES)
