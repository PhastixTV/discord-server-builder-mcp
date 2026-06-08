"""Static validation and safety checks for Discord server blueprints."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .permissions import (
    ADMIN_PERMISSIONS,
    DISCORD_PERMISSIONS,
    PRIVILEGED_PERMISSIONS,
    normalize_permission,
)

TEXT_CHANNEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,99}$")
VALID_CHANNEL_TYPES = {"text", "voice", "forum", "stage"}


@dataclass(frozen=True)
class ValidationMessage:
    severity: str
    path: str
    message: str


@dataclass
class ValidationResult:
    messages: list[ValidationMessage]

    @property
    def errors(self) -> list[ValidationMessage]:
        return [message for message in self.messages if message.severity == "error"]

    @property
    def warnings(self) -> list[ValidationMessage]:
        return [message for message in self.messages if message.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_blueprint(
    blueprint: dict[str, Any],
    *,
    allow_admin: bool = False,
    allow_privileged: bool = False,
    allow_delete: bool = False,
) -> ValidationResult:
    messages: list[ValidationMessage] = []

    def error(path: str, message: str) -> None:
        messages.append(ValidationMessage("error", path, message))

    def warning(path: str, message: str) -> None:
        messages.append(ValidationMessage("warning", path, message))

    if not isinstance(blueprint, dict):
        return ValidationResult([ValidationMessage("error", "$", "Blueprint must be an object.")])

    version = blueprint.get("version")
    if version != 1:
        warning("$.version", "Blueprint version should be 1.")

    safety = blueprint.get("safety") or {}
    if not isinstance(safety, dict):
        error("$.safety", "Safety options must be an object.")
        safety = {}

    if safety.get("delete_unknown_channels") and not allow_delete:
        warning("$.safety.delete_unknown_channels", "Channel deletion is planned but apply still requires --allow-delete.")
    if safety.get("delete_unknown_roles") and not allow_delete:
        warning("$.safety.delete_unknown_roles", "Role deletion is planned but apply still requires --allow-delete.")
    if safety.get("allow_admin_roles") and not allow_admin:
        warning("$.safety.allow_admin_roles", "Administrator permissions still require --allow-admin at apply time.")
    if safety.get("allow_privileged_permissions") and not allow_privileged:
        warning(
            "$.safety.allow_privileged_permissions",
            "Privileged permissions still require --allow-privileged at apply time.",
        )

    admin_allowed = allow_admin and bool(safety.get("allow_admin_roles"))
    privileged_allowed = allow_privileged and bool(safety.get("allow_privileged_permissions"))

    roles = _list_value(blueprint, "roles", "$.roles", messages)
    role_names: set[str] = set()
    for index, role in enumerate(roles):
        path = f"$.roles[{index}]"
        if not isinstance(role, dict):
            error(path, "Role must be an object.")
            continue
        name = _name(role, f"{path}.name", messages)
        if name:
            if name in {"@everyone", "everyone"}:
                error(f"{path}.name", "Do not define @everyone as a role. Use overwrites instead.")
            if name in role_names:
                error(f"{path}.name", f"Duplicate role name: {name}")
            role_names.add(name)
        _validate_permissions(
            role.get("permissions", []),
            f"{path}.permissions",
            messages,
            allow_admin=admin_allowed,
            allow_privileged=privileged_allowed,
        )
        color = role.get("color")
        if color is not None and not _valid_color(str(color)):
            error(f"{path}.color", "Role color must be a hex color like #5865F2.")

    categories = _list_value(blueprint, "categories", "$.categories", messages)
    category_names: set[str] = set()
    channel_names: set[str] = set()

    for index, category in enumerate(categories):
        path = f"$.categories[{index}]"
        if not isinstance(category, dict):
            error(path, "Category must be an object.")
            continue
        name = _name(category, f"{path}.name", messages)
        if name:
            if name in category_names:
                error(f"{path}.name", f"Duplicate category name: {name}")
            category_names.add(name)
        _validate_overwrites(
            category.get("overwrites", []),
            f"{path}.overwrites",
            role_names,
            messages,
            allow_privileged=privileged_allowed,
        )

        channels = _list_value(category, "channels", f"{path}.channels", messages)
        for channel_index, channel in enumerate(channels):
            channel_path = f"{path}.channels[{channel_index}]"
            if not isinstance(channel, dict):
                error(channel_path, "Channel must be an object.")
                continue
            channel_name = _name(channel, f"{channel_path}.name", messages)
            channel_type = str(channel.get("type", "text")).lower()
            if channel_type not in VALID_CHANNEL_TYPES:
                error(f"{channel_path}.type", f"Channel type must be one of: {', '.join(sorted(VALID_CHANNEL_TYPES))}.")
            if channel_name:
                if channel_name in channel_names:
                    error(f"{channel_path}.name", f"Duplicate channel name: {channel_name}")
                channel_names.add(channel_name)
                if channel_type in {"text", "forum"} and not TEXT_CHANNEL_RE.match(channel_name):
                    error(
                        f"{channel_path}.name",
                        "Text and forum channel names must use lowercase letters, numbers, hyphens or underscores.",
                    )
            _validate_overwrites(
                channel.get("overwrites", []),
                f"{channel_path}.overwrites",
                role_names,
                messages,
                allow_privileged=privileged_allowed,
            )

    top_level_channels = _list_value(blueprint, "top_level_channels", "$.top_level_channels", messages, required=False)
    for index, channel in enumerate(top_level_channels):
        path = f"$.top_level_channels[{index}]"
        if not isinstance(channel, dict):
            error(path, "Channel must be an object.")
            continue
        channel_name = _name(channel, f"{path}.name", messages)
        channel_type = str(channel.get("type", "text")).lower()
        if channel_type not in VALID_CHANNEL_TYPES:
            error(f"{path}.type", f"Channel type must be one of: {', '.join(sorted(VALID_CHANNEL_TYPES))}.")
        if channel_name:
            if channel_name in channel_names:
                error(f"{path}.name", f"Duplicate channel name: {channel_name}")
            channel_names.add(channel_name)
            if channel_type in {"text", "forum"} and not TEXT_CHANNEL_RE.match(channel_name):
                error(
                    f"{path}.name",
                    "Text and forum channel names must use lowercase letters, numbers, hyphens or underscores.",
                )
        _validate_overwrites(
            channel.get("overwrites", []),
            f"{path}.overwrites",
            role_names,
            messages,
            allow_privileged=privileged_allowed,
        )

    return ValidationResult(messages)


def format_validation(result: ValidationResult) -> str:
    if not result.messages:
        return "Validation: ok"
    lines = ["Validation:"]
    for message in result.messages:
        lines.append(f"- {message.severity.upper()} {message.path}: {message.message}")
    return "\n".join(lines)


def _list_value(
    parent: dict[str, Any],
    key: str,
    path: str,
    messages: list[ValidationMessage],
    *,
    required: bool = True,
) -> list[Any]:
    value = parent.get(key)
    if value is None:
        if required:
            parent[key] = []
        return []
    if not isinstance(value, list):
        messages.append(ValidationMessage("error", path, "Expected a list."))
        return []
    return value


def _name(parent: dict[str, Any], path: str, messages: list[ValidationMessage]) -> str | None:
    value = parent.get("name")
    if not isinstance(value, str) or not value.strip():
        messages.append(ValidationMessage("error", path, "Name is required."))
        return None
    name = value.strip()
    if len(name) > 100:
        messages.append(ValidationMessage("error", path, "Name must be 100 characters or fewer."))
    return name


def _validate_permissions(
    permissions: Any,
    path: str,
    messages: list[ValidationMessage],
    *,
    allow_admin: bool,
    allow_privileged: bool,
) -> None:
    if permissions is None:
        return
    if not isinstance(permissions, list):
        messages.append(ValidationMessage("error", path, "Permissions must be a list."))
        return

    for index, raw_permission in enumerate(permissions):
        permission = normalize_permission(raw_permission)
        permission_path = f"{path}[{index}]"
        if permission not in DISCORD_PERMISSIONS:
            messages.append(ValidationMessage("error", permission_path, f"Unknown Discord permission: {raw_permission}"))
        if permission in ADMIN_PERMISSIONS and not allow_admin:
            messages.append(
                ValidationMessage(
                    "error",
                    permission_path,
                    "Administrator permission is blocked unless the blueprint and apply command explicitly allow it.",
                )
            )
        if permission in PRIVILEGED_PERMISSIONS and permission not in ADMIN_PERMISSIONS and not allow_privileged:
            messages.append(
                ValidationMessage(
                    "error",
                    permission_path,
                    f"Privileged permission '{permission}' is blocked unless explicitly allowed.",
                )
            )


def _validate_overwrites(
    overwrites: Any,
    path: str,
    role_names: set[str],
    messages: list[ValidationMessage],
    *,
    allow_privileged: bool,
) -> None:
    if overwrites is None:
        return
    if not isinstance(overwrites, list):
        messages.append(ValidationMessage("error", path, "Overwrites must be a list."))
        return
    for index, overwrite in enumerate(overwrites):
        item_path = f"{path}[{index}]"
        if not isinstance(overwrite, dict):
            messages.append(ValidationMessage("error", item_path, "Overwrite must be an object."))
            continue
        target = overwrite.get("target") or overwrite.get("role")
        if not isinstance(target, str) or not target.strip():
            messages.append(ValidationMessage("error", f"{item_path}.target", "Overwrite target is required."))
        elif target not in role_names and target not in {"@everyone", "everyone"}:
            messages.append(
                ValidationMessage(
                    "warning",
                    f"{item_path}.target",
                    f"Overwrite target '{target}' is not defined in this blueprint; it must already exist in Discord.",
                )
            )
        _validate_permissions(
            overwrite.get("allow", []),
            f"{item_path}.allow",
            messages,
            allow_admin=False,
            allow_privileged=allow_privileged,
        )
        _validate_permissions(
            overwrite.get("deny", []),
            f"{item_path}.deny",
            messages,
            allow_admin=False,
            allow_privileged=True,
        )


def _valid_color(value: str) -> bool:
    return bool(re.match(r"^#[0-9a-fA-F]{6}$", value.strip()))
