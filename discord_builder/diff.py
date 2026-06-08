"""Preview plan generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .permissions import normalize_permissions


@dataclass(frozen=True)
class Operation:
    action: str
    resource: str
    name: str
    path: str
    details: tuple[str, ...] = field(default_factory=tuple)
    dangerous: bool = False


def empty_state() -> dict[str, Any]:
    return {"version": 1, "roles": [], "categories": [], "top_level_channels": []}


def build_plan(current: dict[str, Any] | None, desired: dict[str, Any]) -> list[Operation]:
    current = current or empty_state()
    safety = desired.get("safety") or {}
    operations: list[Operation] = []

    current_roles = {_role["name"]: _normalize_role(_role) for _role in current.get("roles", []) if _role.get("name")}
    desired_roles = {_role["name"]: _normalize_role(_role) for _role in desired.get("roles", []) if _role.get("name")}

    for name, role in desired_roles.items():
        if name not in current_roles:
            operations.append(Operation("create", "role", name, f"roles/{name}", _role_details(role)))
            continue
        details = _changed_fields(current_roles[name], role, ["color", "permissions", "hoist", "mentionable"])
        if details:
            operations.append(Operation("update", "role", name, f"roles/{name}", tuple(details)))

    if safety.get("delete_unknown_roles"):
        for name in sorted(set(current_roles) - set(desired_roles)):
            operations.append(Operation("delete", "role", name, f"roles/{name}", ("not present in blueprint",), True))

    current_categories = {
        category["name"]: _normalize_category(category)
        for category in current.get("categories", [])
        if category.get("name")
    }
    desired_categories = {
        category["name"]: _normalize_category(category)
        for category in desired.get("categories", [])
        if category.get("name")
    }

    for name, category in desired_categories.items():
        if name not in current_categories:
            operations.append(Operation("create", "category", name, f"categories/{name}", _overwrite_details(category)))
            continue
        details = _changed_fields(current_categories[name], category, ["overwrites"])
        if details:
            operations.append(Operation("update", "category", name, f"categories/{name}", tuple(details)))

    current_channels = _flatten_channels(current)
    desired_channels = _flatten_channels(desired)

    for name, channel in desired_channels.items():
        if name not in current_channels:
            operations.append(Operation("create", "channel", name, _channel_path(channel), _channel_details(channel)))
            continue
        details = _changed_fields(
            current_channels[name],
            channel,
            ["type", "category", "topic", "overwrites", "nsfw", "slowmode_seconds", "bitrate", "user_limit"],
        )
        if details:
            operations.append(Operation("update", "channel", name, _channel_path(channel), tuple(details)))

    if safety.get("delete_unknown_channels"):
        for name in sorted(set(current_channels) - set(desired_channels)):
            channel = current_channels[name]
            operations.append(Operation("delete", "channel", name, _channel_path(channel), ("not present in blueprint",), True))

    if safety.get("delete_unknown_channels"):
        for name in sorted(set(current_categories) - set(desired_categories)):
            operations.append(Operation("delete", "category", name, f"categories/{name}", ("not present in blueprint",), True))

    return operations


def format_plan(operations: list[Operation]) -> str:
    if not operations:
        return "Plan: no changes"
    lines = ["Plan:"]
    for operation in operations:
        marker = " !" if operation.dangerous else ""
        detail = f" ({'; '.join(operation.details)})" if operation.details else ""
        lines.append(
            f"- {operation.action.upper():6} {operation.resource:<8} {operation.path}{marker}{detail}"
        )
    return "\n".join(lines)


def plan_summary(operations: list[Operation]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for operation in operations:
        key = f"{operation.action}_{operation.resource}"
        summary[key] = summary.get(key, 0) + 1
    return summary


def _normalize_role(role: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": role.get("name"),
        "color": _normalize_color(role.get("color")),
        "permissions": normalize_permissions(role.get("permissions", [])),
        "hoist": bool(role.get("hoist", False)),
        "mentionable": bool(role.get("mentionable", False)),
    }


def _normalize_category(category: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": category.get("name"),
        "overwrites": _normalize_overwrites(category.get("overwrites", category.get("permissions", []))),
    }


def _normalize_channel(channel: dict[str, Any], category_name: str | None) -> dict[str, Any]:
    return {
        "name": channel.get("name"),
        "type": str(channel.get("type", "text")).lower(),
        "category": category_name,
        "topic": channel.get("topic", channel.get("description")),
        "overwrites": _normalize_overwrites(channel.get("overwrites", channel.get("permissions", []))),
        "nsfw": bool(channel.get("nsfw", False)),
        "slowmode_seconds": int(channel.get("slowmode_seconds", 0) or 0),
        "bitrate": channel.get("bitrate"),
        "user_limit": channel.get("user_limit"),
    }


def _normalize_overwrites(overwrites: Any) -> list[dict[str, Any]]:
    if not isinstance(overwrites, list):
        return []
    normalized = []
    for overwrite in overwrites:
        if not isinstance(overwrite, dict):
            continue
        target = overwrite.get("target", overwrite.get("role"))
        if not target:
            continue
        normalized.append(
            {
                "target": str(target),
                "allow": normalize_permissions(overwrite.get("allow", [])),
                "deny": normalize_permissions(overwrite.get("deny", [])),
            }
        )
    return sorted(normalized, key=lambda item: item["target"])


def _flatten_channels(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    channels: dict[str, dict[str, Any]] = {}
    for category in document.get("categories", []):
        category_name = category.get("name")
        for channel in category.get("channels", []):
            if channel.get("name"):
                channels[channel["name"]] = _normalize_channel(channel, category_name)
    for channel in document.get("top_level_channels", []) or []:
        if channel.get("name"):
            channels[channel["name"]] = _normalize_channel(channel, None)
    return channels


def _changed_fields(before: dict[str, Any], after: dict[str, Any], fields: list[str]) -> list[str]:
    changed = []
    for field_name in fields:
        if before.get(field_name) != after.get(field_name):
            changed.append(f"{field_name}: {before.get(field_name)!r} -> {after.get(field_name)!r}")
    return changed


def _role_details(role: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        detail
        for detail in (
            f"color {role['color']}" if role.get("color") else None,
            f"permissions {', '.join(role['permissions'])}" if role.get("permissions") else None,
        )
        if detail
    )


def _overwrite_details(item: dict[str, Any]) -> tuple[str, ...]:
    overwrites = item.get("overwrites") or []
    return (f"{len(overwrites)} overwrites",) if overwrites else ()


def _channel_details(channel: dict[str, Any]) -> tuple[str, ...]:
    details = [f"type {channel['type']}"]
    if channel.get("category"):
        details.append(f"category {channel['category']}")
    if channel.get("topic"):
        details.append("topic set")
    return tuple(details)


def _channel_path(channel: dict[str, Any]) -> str:
    if channel.get("category"):
        return f"categories/{channel['category']}/channels/{channel['name']}"
    return f"top_level_channels/{channel['name']}"


def _normalize_color(color: Any) -> str | None:
    if color is None:
        return None
    value = str(color).strip()
    if value == "#000000":
        return None
    return value.upper()
