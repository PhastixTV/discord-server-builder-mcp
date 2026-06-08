"""Optional MCP server entrypoint."""

from __future__ import annotations

import asyncio
import os
from typing import Any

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
    async def backup_guild(guild_id: int) -> dict[str, Any]:
        state = await _live_state(guild_id, token_env)
        path = write_backup(guild_id, state)
        return {"path": str(path), "guild_id": guild_id}

    @mcp.tool()
    async def preview_live_guild(path: str, guild_id: int) -> dict[str, Any]:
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
        guild_id: int,
        confirmation: str,
        allow_delete: bool = False,
        allow_admin: bool = False,
        allow_privileged: bool = False,
    ) -> dict[str, Any]:
        if os.getenv("DISCORD_BUILDER_ENABLE_APPLY") != "1":
            return {"ok": False, "error": "MCP apply is disabled. Set DISCORD_BUILDER_ENABLE_APPLY=1."}
        expected = f"APPLY:{guild_id}"
        if confirmation != expected:
            return {"ok": False, "error": f"Confirmation must be exactly {expected}."}

        from .apply import apply_blueprint_to_guild
        from .discord_api import DiscordSession, serialize_guild

        blueprint = load_blueprint(path)
        result = validate_blueprint(
            blueprint,
            allow_delete=allow_delete,
            allow_admin=allow_admin,
            allow_privileged=allow_privileged,
        )
        if not result.ok:
            return {"ok": False, "validation": format_validation(result)}

        token = _token(token_env)
        async with DiscordSession(token) as session:
            guild = await session.guild(guild_id)
            backup_path = write_backup(guild_id, serialize_guild(guild))
            await apply_blueprint_to_guild(
                guild,
                blueprint,
                allow_delete=allow_delete,
                allow_admin=allow_admin,
                allow_privileged=allow_privileged,
            )
        return {"ok": True, "backup": str(backup_path)}

    mcp.run()


async def _live_state(guild_id: int, token_env: str) -> dict[str, Any]:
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
