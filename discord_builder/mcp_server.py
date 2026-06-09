"""Optional MCP server entrypoint."""

from __future__ import annotations

import inspect
import os
from typing import Any, Awaitable, Callable

from .admin import (
    copy_channel_overwrites_in_guild,
    create_category_in_guild,
    create_forum_channel_in_guild,
    create_voice_channel_in_guild,
    delete_category_in_guild,
    diff_backup_document_vs_live,
    edit_guild_settings_in_guild,
    edit_onboarding_in_guild,
    edit_role_in_guild,
    edit_welcome_screen_in_guild,
    error_response,
    exception_response,
    get_forum_tags_result,
    get_guild_features_result,
    get_new_member_welcome_result,
    get_onboarding_result,
    get_system_channel_result,
    get_welcome_screen_result,
    list_backup_files,
    list_channels_in_category_result,
    list_role_members_result,
    move_channel_in_guild,
    rename_channel_in_guild,
    require_confirmation,
    require_delete_allowed,
    restrict_channel_to_role_in_guild,
    set_afk_channel_in_guild,
    set_default_role_result,
    set_forum_tags_in_guild,
    set_role_position_in_guild,
    set_voice_channel_bitrate_in_guild,
    set_voice_channel_limit_in_guild,
    show_backup_file,
    sync_channel_to_category_in_guild,
    validate_overwrites_result,
)
from .backup import write_backup
from .diff import build_plan, empty_state, format_plan, plan_summary
from .loader import load_blueprint, load_document
from .validation import format_validation, validate_blueprint


def run(*, token_env: str = "DISCORD_BOT_TOKEN") -> None:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError("Install the 'mcp' package to run the MCP server.") from exc

    mcp = FastMCP("discord-server-builder")
    _register_tools(mcp, token_env=token_env)
    mcp.run()


def _register_tools(mcp, *, token_env: str = "DISCORD_BOT_TOKEN") -> None:
    @mcp.tool()
    def validate_blueprint_file(path: str, allow_admin: bool = False, allow_privileged: bool = False) -> dict[str, Any]:
        blueprint = load_blueprint(path)
        result = validate_blueprint(blueprint, allow_admin=allow_admin, allow_privileged=allow_privileged)
        return {
            "ok": result.ok,
            "text": format_validation(result),
            "messages": [message.__dict__ for message in result.messages],
        }

    @mcp.tool()
    def preview_blueprint_file(path: str, state_path: str | None = None) -> dict[str, Any]:
        blueprint = load_blueprint(path)
        current = empty_state()
        if state_path:
            document = load_document(state_path)
            current = document.get("blueprint", document)
        result = validate_blueprint(blueprint)
        plan = build_plan(current, blueprint)
        return {
            "ok": result.ok,
            "validation": format_validation(result),
            "plan": format_plan(plan),
            "summary": plan_summary(plan),
        }

    @mcp.tool()
    async def backup_guild(guild_id: str) -> dict[str, Any]:
        state = await _live_state(guild_id, token_env)
        path = write_backup(guild_id, state)
        return {"ok": True, "path": str(path), "guild_id": str(guild_id)}

    @mcp.tool()
    async def preview_live_guild(path: str, guild_id: str) -> dict[str, Any]:
        blueprint = load_blueprint(path)
        current = await _live_state(guild_id, token_env)
        result = validate_blueprint(blueprint)
        plan = build_plan(current, blueprint)
        return {
            "ok": result.ok,
            "validation": format_validation(result),
            "plan": format_plan(plan),
            "summary": plan_summary(plan),
        }

    @mcp.tool()
    async def apply_blueprint_file(
        path: str,
        guild_id: str,
        confirmation: str,
        allow_delete: bool = False,
        allow_admin: bool = False,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked

        from .apply import apply_blueprint_to_guild
        from .discord_api import serialize_guild

        try:
            blueprint = load_blueprint(path)
            result = validate_blueprint(
                blueprint,
                allow_delete=allow_delete,
                allow_admin=allow_admin,
                allow_privileged=allow_privileged,
            )
            if not result.ok:
                return {"ok": False, "validation": format_validation(result)}

            async def apply(guild):
                backup_path = write_backup(guild_id, serialize_guild(guild))
                await apply_blueprint_to_guild(
                    guild,
                    blueprint,
                    allow_delete=allow_delete,
                    allow_admin=allow_admin,
                    allow_privileged=allow_privileged,
                )
                return {"ok": True, "backup": str(backup_path)}

            return await _with_guild(guild_id, token_env, apply)
        except Exception as exc:
            return exception_response(exc)

    @mcp.tool()
    async def list_channels_in_category(guild_id: str, category_ref: str) -> dict[str, Any]:
        return await _with_guild(guild_id, token_env, lambda guild: list_channels_in_category_result(guild, category_ref))

    @mcp.tool()
    async def get_guild_features(guild_id: str) -> dict[str, Any]:
        return await _with_guild(guild_id, token_env, get_guild_features_result)

    @mcp.tool()
    async def get_system_channel(guild_id: str) -> dict[str, Any]:
        return await _with_guild(guild_id, token_env, get_system_channel_result)

    @mcp.tool()
    def list_backups(guild_id: str, backup_dir: str = "backups") -> dict[str, Any]:
        return list_backup_files(guild_id, backup_dir)

    @mcp.tool()
    def show_backup(path: str) -> dict[str, Any]:
        return show_backup_file(path)

    @mcp.tool()
    async def diff_backup_vs_live(guild_id: str, backup_path: str) -> dict[str, Any]:
        try:
            backup_document = load_document(backup_path)
            current = await _live_state(guild_id, token_env)
            return diff_backup_document_vs_live(current, backup_document)
        except Exception as exc:
            return exception_response(exc)

    @mcp.tool()
    async def create_category(
        guild_id: str,
        name: str,
        confirmation: str,
        overwrites: list[dict[str, Any]] | None = None,
        position: int | None = None,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: create_category_in_guild(
                guild,
                guild_id,
                name=name,
                overwrites=overwrites,
                position=position,
                allow_privileged=allow_privileged,
            ),
        )

    @mcp.tool()
    async def delete_category(
        guild_id: str,
        category_ref: str,
        confirmation: str,
        allow_delete: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        blocked = require_delete_allowed(allow_delete)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: delete_category_in_guild(guild, guild_id, category_ref=category_ref, allow_delete=allow_delete),
        )

    @mcp.tool()
    async def move_channel(
        guild_id: str,
        channel_ref: str,
        confirmation: str,
        category_ref: str | None = None,
        position: int | None = None,
        sync_permissions: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: move_channel_in_guild(
                guild,
                guild_id,
                channel_ref=channel_ref,
                category_ref=category_ref,
                position=position,
                sync_permissions=sync_permissions,
            ),
        )

    @mcp.tool()
    async def rename_channel(guild_id: str, channel_ref: str, new_name: str, confirmation: str) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: rename_channel_in_guild(guild, guild_id, channel_ref=channel_ref, new_name=new_name),
        )

    @mcp.tool()
    async def create_voice_channel(
        guild_id: str,
        name: str,
        confirmation: str,
        category_ref: str | None = None,
        bitrate: int | None = None,
        user_limit: int | None = None,
        overwrites: list[dict[str, Any]] | None = None,
        position: int | None = None,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: create_voice_channel_in_guild(
                guild,
                guild_id,
                name=name,
                category_ref=category_ref,
                bitrate=bitrate,
                user_limit=user_limit,
                overwrites=overwrites,
                position=position,
                allow_privileged=allow_privileged,
            ),
        )

    @mcp.tool()
    async def set_voice_channel_limit(
        guild_id: str,
        channel_ref: str,
        user_limit: int,
        confirmation: str,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: set_voice_channel_limit_in_guild(guild, guild_id, channel_ref=channel_ref, user_limit=user_limit),
        )

    @mcp.tool()
    async def set_voice_channel_bitrate(
        guild_id: str,
        channel_ref: str,
        bitrate: int,
        confirmation: str,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: set_voice_channel_bitrate_in_guild(guild, guild_id, channel_ref=channel_ref, bitrate=bitrate),
        )

    @mcp.tool()
    async def set_afk_channel(
        guild_id: str,
        confirmation: str,
        channel_ref: str | None = None,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: set_afk_channel_in_guild(
                guild,
                guild_id,
                channel_ref=channel_ref,
                timeout_seconds=timeout_seconds,
            ),
        )

    @mcp.tool()
    async def edit_role(
        guild_id: str,
        role_ref: str,
        confirmation: str,
        name: str | None = None,
        color: str | None = None,
        permissions: list[str] | None = None,
        hoist: bool | None = None,
        mentionable: bool | None = None,
        allow_admin: bool = False,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: edit_role_in_guild(
                guild,
                guild_id,
                role_ref=role_ref,
                name=name,
                color=color,
                permissions=permissions,
                hoist=hoist,
                mentionable=mentionable,
                allow_admin=allow_admin,
                allow_privileged=allow_privileged,
            ),
        )

    @mcp.tool()
    async def set_role_position(
        guild_id: str,
        role_ref: str,
        position: int,
        confirmation: str,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: set_role_position_in_guild(guild, guild_id, role_ref=role_ref, position=position),
        )

    @mcp.tool()
    async def list_role_members(guild_id: str, role_ref: str) -> dict[str, Any]:
        return await _with_guild(guild_id, token_env, lambda guild: list_role_members_result(guild, role_ref))

    @mcp.tool()
    def set_default_role(guild_id: str, role_ref: str) -> dict[str, Any]:
        return {**set_default_role_result(), "guild_id": str(guild_id), "role_ref": role_ref}

    @mcp.tool()
    async def restrict_channel_to_role(
        guild_id: str,
        channel_ref: str,
        role_ref: str,
        confirmation: str,
        allow_permissions: list[str] | None = None,
        deny_everyone_permissions: list[str] | None = None,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: restrict_channel_to_role_in_guild(
                guild,
                guild_id,
                channel_ref=channel_ref,
                role_ref=role_ref,
                allow_permissions=allow_permissions,
                deny_everyone_permissions=deny_everyone_permissions,
                allow_privileged=allow_privileged,
            ),
        )

    @mcp.tool()
    async def sync_channel_to_category(
        guild_id: str,
        channel_ref: str,
        confirmation: str,
        category_ref: str | None = None,
        allow_delete: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        blocked = require_delete_allowed(allow_delete)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: sync_channel_to_category_in_guild(
                guild,
                guild_id,
                channel_ref=channel_ref,
                category_ref=category_ref,
                allow_delete=allow_delete,
            ),
        )

    @mcp.tool()
    async def copy_channel_overwrites(
        guild_id: str,
        source_channel_ref: str,
        target_channel_ref: str,
        confirmation: str,
        allow_delete: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        blocked = require_delete_allowed(allow_delete)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: copy_channel_overwrites_in_guild(
                guild,
                guild_id,
                source_channel_ref=source_channel_ref,
                target_channel_ref=target_channel_ref,
                allow_delete=allow_delete,
            ),
        )

    @mcp.tool()
    async def validate_overwrites(
        guild_id: str,
        overwrites: list[dict[str, Any]] | None = None,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: validate_overwrites_result(guild, overwrites, allow_privileged=allow_privileged),
        )

    @mcp.tool()
    async def create_forum_channel(
        guild_id: str,
        name: str,
        confirmation: str,
        category_ref: str | None = None,
        topic: str | None = None,
        tags: list[dict[str, Any]] | None = None,
        overwrites: list[dict[str, Any]] | None = None,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: create_forum_channel_in_guild(
                guild,
                guild_id,
                name=name,
                category_ref=category_ref,
                topic=topic,
                tags=tags,
                overwrites=overwrites,
                allow_privileged=allow_privileged,
            ),
        )

    @mcp.tool()
    async def set_forum_tags(
        guild_id: str,
        forum_ref: str,
        tags: list[dict[str, Any]],
        confirmation: str,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: set_forum_tags_in_guild(guild, guild_id, forum_ref=forum_ref, tags=tags),
        )

    @mcp.tool()
    async def get_forum_tags(guild_id: str, forum_ref: str) -> dict[str, Any]:
        return await _with_guild(guild_id, token_env, lambda guild: get_forum_tags_result(guild, forum_ref))

    @mcp.tool()
    async def edit_guild_settings(
        guild_id: str,
        confirmation: str,
        name: str | None = None,
        description: str | None = None,
        default_notifications: str | None = None,
        verification_level: str | None = None,
        explicit_content_filter: str | None = None,
        preferred_locale: str | None = None,
        system_channel_ref: str | None = None,
        rules_channel_ref: str | None = None,
        public_updates_channel_ref: str | None = None,
        premium_progress_bar_enabled: bool | None = None,
        invites_disabled: bool | None = None,
        raid_alerts_disabled: bool | None = None,
        system_channel_flags: dict[str, bool] | None = None,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: edit_guild_settings_in_guild(
                guild,
                guild_id,
                name=name,
                description=description,
                default_notifications=default_notifications,
                verification_level=verification_level,
                explicit_content_filter=explicit_content_filter,
                preferred_locale=preferred_locale,
                system_channel_ref=system_channel_ref,
                rules_channel_ref=rules_channel_ref,
                public_updates_channel_ref=public_updates_channel_ref,
                premium_progress_bar_enabled=premium_progress_bar_enabled,
                invites_disabled=invites_disabled,
                raid_alerts_disabled=raid_alerts_disabled,
                system_channel_flags=system_channel_flags,
            ),
        )

    @mcp.tool()
    async def get_welcome_screen(guild_id: str) -> dict[str, Any]:
        return await _with_guild(guild_id, token_env, get_welcome_screen_result)

    @mcp.tool()
    async def edit_welcome_screen(
        guild_id: str,
        confirmation: str,
        description: str | None = None,
        enabled: bool | None = None,
        welcome_channels: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: edit_welcome_screen_in_guild(
                guild,
                guild_id,
                description=description,
                enabled=enabled,
                welcome_channels=welcome_channels,
            ),
        )

    @mcp.tool()
    async def get_onboarding(guild_id: str) -> dict[str, Any]:
        return await _with_guild(guild_id, token_env, get_onboarding_result)

    @mcp.tool()
    async def edit_onboarding(
        guild_id: str,
        confirmation: str,
        prompts: list[dict[str, Any]] | None = None,
        default_channels: list[str] | None = None,
        enabled: bool | None = None,
        mode: str | None = None,
    ) -> dict[str, Any]:
        blocked = _mutation_blocked(guild_id, confirmation)
        if blocked:
            return blocked
        return await _with_guild(
            guild_id,
            token_env,
            lambda guild: edit_onboarding_in_guild(
                guild,
                guild_id,
                prompts=prompts,
                default_channels=default_channels,
                enabled=enabled,
                mode=mode,
            ),
        )

    @mcp.tool()
    def get_new_member_welcome(guild_id: str) -> dict[str, Any]:
        return {**get_new_member_welcome_result(), "guild_id": str(guild_id)}


async def _with_guild(
    guild_id: str,
    token_env: str,
    callback: Callable[[Any], dict[str, Any] | Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    # A fresh session per call keeps MCP tools stateless; the bot client lifecycle
    # is short-lived by design rather than being held open between requests.
    from .discord_api import DiscordSession

    try:
        token = _token(token_env)
        async with DiscordSession(token) as session:
            guild = await session.guild(guild_id)
            result = callback(guild)
            if inspect.isawaitable(result):
                return await result
            return result
    except Exception as exc:
        return exception_response(exc)


async def _live_state(guild_id: str, token_env: str) -> dict[str, Any]:
    from .discord_api import DiscordSession, serialize_guild

    token = _token(token_env)
    async with DiscordSession(token) as session:
        guild = await session.guild(guild_id)
        return serialize_guild(guild)


def _token(token_env: str) -> str:
    token = os.getenv(token_env)
    if not token:
        raise RuntimeError(f"Set {token_env} to a Discord bot token.")
    return token


def _mutation_blocked(guild_id: str, confirmation: str) -> dict[str, Any] | None:
    if os.getenv("DISCORD_BUILDER_ENABLE_APPLY") != "1":
        return error_response("MCP mutations are disabled. Set DISCORD_BUILDER_ENABLE_APPLY=1.")
    return require_confirmation(guild_id, confirmation)
