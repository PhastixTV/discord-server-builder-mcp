"""Backup file creation and rollback helpers."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .loader import write_json


def backup_document(guild_id: int | str, blueprint: dict[str, Any]) -> dict[str, Any]:
    return {
        "backup_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "guild_id": str(guild_id),
        "blueprint": blueprint,
    }


def write_backup(guild_id: int | str, blueprint: dict[str, Any], backup_dir: str | Path = "backups") -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = Path(backup_dir) / f"{guild_id}-{timestamp}.json"
    return write_json(target, backup_document(guild_id, blueprint))


def rollback_blueprint(blueprint: dict[str, Any]) -> dict[str, Any]:
    rollback = deepcopy(blueprint)
    safety = rollback.setdefault("safety", {})
    safety["delete_unknown_channels"] = True
    safety["delete_unknown_roles"] = True
    return rollback
