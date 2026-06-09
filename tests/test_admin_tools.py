import inspect
import os
import unittest
from pathlib import Path
from types import SimpleNamespace

import discord

from discord_builder.admin import (
    ResolveError,
    build_permission_overwrites,
    delete_category_in_guild,
    resolve_role,
)
from discord_builder.discord_api import serialize_forum_tag
from discord_builder.mcp_server import _register_tools


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def decorator(function):
            self.tools[function.__name__] = function
            return function

        return decorator


class Role:
    def __init__(self, id, name):
        self.id = id
        self.name = name
        self.managed = False

    def is_default(self):
        return self.name == "@everyone"


class CategoryChannel:
    def __init__(self, id, name, events):
        self.id = id
        self.name = name
        self.position = 0
        self.channels = []
        self.deleted = False
        self._events = events

    async def delete(self, *, reason=None):
        self._events.append(("delete", self.deleted))
        self.deleted = True


class AdminToolTests(unittest.IsolatedAsyncioTestCase):
    def test_mcp_guild_id_parameters_are_strings(self):
        mcp = FakeMCP()
        _register_tools(mcp, token_env="DISCORD_BOT_TOKEN")

        for name, tool in mcp.tools.items():
            if "guild_id" not in inspect.signature(tool).parameters:
                continue
            annotations = inspect.get_annotations(tool, eval_str=True)
            with self.subTest(tool=name):
                self.assertIs(annotations["guild_id"], str)

    async def test_mutating_tool_requires_confirmation_before_live_access(self):
        mcp = FakeMCP()
        _register_tools(mcp, token_env="DISCORD_BOT_TOKEN")
        previous = os.environ.get("DISCORD_BUILDER_ENABLE_APPLY")
        os.environ["DISCORD_BUILDER_ENABLE_APPLY"] = "1"
        try:
            result = await mcp.tools["create_category"]("123", "Staff", "WRONG")
        finally:
            if previous is None:
                os.environ.pop("DISCORD_BUILDER_ENABLE_APPLY", None)
            else:
                os.environ["DISCORD_BUILDER_ENABLE_APPLY"] = previous

        self.assertFalse(result["ok"])
        self.assertIn("APPLY:123", result["error"])

    async def test_destructive_overwrite_tool_requires_allow_delete_before_live_access(self):
        mcp = FakeMCP()
        _register_tools(mcp, token_env="DISCORD_BOT_TOKEN")
        previous = os.environ.get("DISCORD_BUILDER_ENABLE_APPLY")
        os.environ["DISCORD_BUILDER_ENABLE_APPLY"] = "1"
        try:
            result = await mcp.tools["copy_channel_overwrites"]("123", "source", "target", "APPLY:123")
        finally:
            if previous is None:
                os.environ.pop("DISCORD_BUILDER_ENABLE_APPLY", None)
            else:
                os.environ["DISCORD_BUILDER_ENABLE_APPLY"] = previous

        self.assertFalse(result["ok"])
        self.assertIn("allow_delete", result["error"])

    async def test_delete_category_writes_backup_before_delete(self):
        events = []
        category = CategoryChannel(10, "Old", events)
        guild = SimpleNamespace(categories=[category], channels=[category], default_role=Role(0, "@everyone"))

        def snapshotter(current_guild):
            events.append(("snapshot", category.deleted))
            return {"version": 1}

        def backup_writer(guild_id, blueprint, backup_dir):
            events.append(("backup", category.deleted))
            return Path("backup.json")

        result = await delete_category_in_guild(
            guild,
            "123",
            category_ref="Old",
            allow_delete=True,
            backup_writer=backup_writer,
            snapshotter=snapshotter,
        )

        self.assertTrue(result["ok"])
        self.assertEqual(events, [("snapshot", False), ("backup", False), ("delete", False)])

    def test_permission_overwrite_transformation_normalizes_aliases(self):
        everyone = Role(0, "@everyone")
        member = Role(1, "Member")
        guild = SimpleNamespace(default_role=everyone, roles=[everyone, member])

        overwrites = build_permission_overwrites(
            guild,
            [
                {"target": "@everyone", "deny": ["read_messages"]},
                {"target": "Member", "allow": ["read_messages"]},
            ],
        )

        self.assertIs(overwrites[everyone].view_channel, False)
        self.assertIs(overwrites[member].view_channel, True)

    def test_forum_tag_serialization_is_json_safe(self):
        tag = discord.ForumTag(name="Guide", emoji="?", moderated=True)

        self.assertEqual(
            serialize_forum_tag(tag),
            {"name": "Guide", "emoji": "?", "moderated": True},
        )

    def test_role_resolver_requires_unique_names(self):
        first = Role(1, "Member")
        second = Role(2, "Member")
        guild = SimpleNamespace(default_role=Role(0, "@everyone"), roles=[first, second])

        self.assertIs(resolve_role(guild, "1"), first)
        with self.assertRaises(ResolveError):
            resolve_role(guild, "Member")
        with self.assertRaises(ResolveError):
            resolve_role(guild, "Missing")


if __name__ == "__main__":
    unittest.main()
