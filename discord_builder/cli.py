"""Command line interface for safe Discord server blueprint workflows."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from .backup import rollback_blueprint, write_backup
from .diff import build_plan, empty_state, format_plan, plan_summary
from .loader import BlueprintLoadError, load_blueprint, load_document, write_json
from .validation import format_validation, validate_blueprint


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="discord-builder")
    parser.add_argument("--version", action="store_true", help="Print version and exit.")
    subparsers = parser.add_subparsers(dest="command")

    validate = subparsers.add_parser("validate", help="Validate a blueprint without contacting Discord.")
    validate.add_argument("blueprint")
    _safety_flags(validate)

    preview = subparsers.add_parser("preview", help="Show the dry-run plan for a blueprint.")
    preview.add_argument("blueprint")
    preview.add_argument("--state", help="Current-state JSON/backup file. If omitted, previews against an empty server.")
    preview.add_argument("--guild-id", type=int, help="Fetch current state from Discord before previewing.")
    preview.add_argument("--token-env", default="DISCORD_BOT_TOKEN", help="Environment variable containing the bot token.")
    preview.add_argument("--json", action="store_true", help="Print machine-readable output.")
    _safety_flags(preview)

    export = subparsers.add_parser("export", help="Export the current Discord guild structure as a blueprint.")
    export.add_argument("--guild-id", type=int, required=True)
    export.add_argument("--out", required=True)
    export.add_argument("--token-env", default="DISCORD_BOT_TOKEN")

    backup = subparsers.add_parser("backup", help="Write a timestamped backup from the live Discord guild.")
    backup.add_argument("--guild-id", type=int, required=True)
    backup.add_argument("--out-dir", default="backups")
    backup.add_argument("--token-env", default="DISCORD_BOT_TOKEN")

    apply = subparsers.add_parser("apply", help="Apply a blueprint after preview and explicit confirmation.")
    apply.add_argument("blueprint")
    apply.add_argument("--guild-id", type=int, required=True)
    apply.add_argument("--confirm", help="Required exact value: APPLY:<guild-id>")
    apply.add_argument("--backup-dir", default="backups")
    apply.add_argument("--token-env", default="DISCORD_BOT_TOKEN")
    _safety_flags(apply)

    rollback = subparsers.add_parser("rollback", help="Apply a backup snapshot as a rollback blueprint.")
    rollback.add_argument("backup")
    rollback.add_argument("--guild-id", type=int, required=True)
    rollback.add_argument("--confirm", help="Required exact value: ROLLBACK:<guild-id>")
    rollback.add_argument("--backup-dir", default="backups")
    rollback.add_argument("--token-env", default="DISCORD_BOT_TOKEN")
    _safety_flags(rollback)

    mcp = subparsers.add_parser("mcp-server", help="Run the optional MCP server over stdio.")
    mcp.add_argument("--token-env", default="DISCORD_BOT_TOKEN")

    return parser


def main_sync(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "mcp-server":
        try:
            from .mcp_server import run

            run(token_env=args.token_env)
            raise SystemExit(0)
        except KeyboardInterrupt:
            raise SystemExit(130)
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            raise SystemExit(2)

    try:
        raise SystemExit(asyncio.run(main_with_args(args, parser=parser)))
    except KeyboardInterrupt:
        raise SystemExit(130)


async def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return await main_with_args(args, parser=parser)


async def main_with_args(args, *, parser: argparse.ArgumentParser) -> int:
    if args.version:
        from . import __version__

        print(__version__)
        return 0
    if not args.command:
        parser.print_help()
        return 2

    try:
        if args.command == "validate":
            return _validate_command(args)
        if args.command == "preview":
            return await _preview_command(args)
        if args.command == "export":
            return await _export_command(args)
        if args.command == "backup":
            return await _backup_command(args)
        if args.command == "apply":
            return await _apply_command(args)
        if args.command == "rollback":
            return await _rollback_command(args)
    except BlueprintLoadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 2


def _validate_command(args) -> int:
    blueprint = load_blueprint(args.blueprint)
    result = validate_blueprint(
        blueprint,
        allow_delete=args.allow_delete,
        allow_admin=args.allow_admin,
        allow_privileged=args.allow_privileged,
    )
    print(format_validation(result))
    return 0 if result.ok else 2


async def _preview_command(args) -> int:
    blueprint = load_blueprint(args.blueprint)
    current = await _current_state(args)
    result = validate_blueprint(
        blueprint,
        allow_delete=args.allow_delete,
        allow_admin=args.allow_admin,
        allow_privileged=args.allow_privileged,
    )
    plan = build_plan(current, blueprint)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "ok": result.ok,
                    "validation": [message.__dict__ for message in result.messages],
                    "summary": plan_summary(plan),
                    "operations": [operation.__dict__ for operation in plan],
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(format_validation(result))
        print(format_plan(plan))
    return 0 if result.ok else 2


async def _export_command(args) -> int:
    state = await _live_state(args.guild_id, args.token_env)
    write_json(args.out, state)
    print(f"Exported guild {args.guild_id} to {args.out}")
    return 0


async def _backup_command(args) -> int:
    state = await _live_state(args.guild_id, args.token_env)
    path = write_backup(args.guild_id, state, args.out_dir)
    print(f"Backup written: {path}")
    return 0


async def _apply_command(args) -> int:
    expected = f"APPLY:{args.guild_id}"
    if args.confirm != expected:
        print(f"Refusing to apply. Re-run with --confirm {expected}", file=sys.stderr)
        await _preview_command(args)
        return 2

    blueprint = load_blueprint(args.blueprint)
    return await _apply_loaded_blueprint(args, blueprint, confirmation_label="apply")


async def _rollback_command(args) -> int:
    expected = f"ROLLBACK:{args.guild_id}"
    if args.confirm != expected:
        print(f"Refusing to rollback. Re-run with --confirm {expected}", file=sys.stderr)
        document = load_document(args.backup)
        plan = build_plan(empty_state(), rollback_blueprint(document.get("blueprint", document)))
        print(format_plan(plan))
        return 2

    document = load_document(args.backup)
    blueprint = rollback_blueprint(document.get("blueprint", document))
    if not args.allow_delete:
        print("Rollback can delete resources and requires --allow-delete.", file=sys.stderr)
        return 2
    return await _apply_loaded_blueprint(args, blueprint, confirmation_label="rollback")


async def _apply_loaded_blueprint(args, blueprint: dict[str, Any], *, confirmation_label: str) -> int:
    from .apply import apply_blueprint_to_guild
    from .discord_api import DiscordSession, serialize_guild

    result = validate_blueprint(
        blueprint,
        allow_delete=args.allow_delete,
        allow_admin=args.allow_admin,
        allow_privileged=args.allow_privileged,
    )
    if not result.ok:
        print(format_validation(result), file=sys.stderr)
        return 2

    token = _token(args.token_env)
    async with DiscordSession(token) as session:
        guild = await session.guild(args.guild_id)
        current = serialize_guild(guild)
        plan = build_plan(current, blueprint)
        print(format_validation(result))
        print(format_plan(plan))
        backup_path = write_backup(args.guild_id, current, args.backup_dir)
        print(f"Pre-{confirmation_label} backup written: {backup_path}")

        async def progress(message: str) -> None:
            print(f"[apply] {message}")

        await apply_blueprint_to_guild(
            guild,
            blueprint,
            allow_delete=args.allow_delete,
            allow_admin=args.allow_admin,
            allow_privileged=args.allow_privileged,
            progress=progress,
        )
    return 0


async def _current_state(args) -> dict[str, Any]:
    if getattr(args, "guild_id", None):
        return await _live_state(args.guild_id, args.token_env)
    if getattr(args, "state", None):
        document = load_document(args.state)
        return document.get("blueprint", document)
    return empty_state()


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


def _safety_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--allow-delete", action="store_true", help="Permit planned delete operations.")
    parser.add_argument("--allow-admin", action="store_true", help="Permit Administrator permissions.")
    parser.add_argument("--allow-privileged", action="store_true", help="Permit moderation or management permissions.")
