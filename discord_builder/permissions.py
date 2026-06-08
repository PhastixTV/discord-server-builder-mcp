"""Permission normalization and safety metadata."""

PERMISSION_ALIASES = {
    "read_messages": "view_channel",
    "read_message_history": "read_message_history",
    "use_slash_commands": "use_application_commands",
    "manage_emojis": "manage_expressions",
    "manage_emojis_and_stickers": "manage_expressions",
    "external_emojis": "use_external_emojis",
    "external_stickers": "use_external_stickers",
}

DISCORD_PERMISSIONS = {
    "add_reactions",
    "administrator",
    "attach_files",
    "ban_members",
    "change_nickname",
    "connect",
    "create_events",
    "create_expressions",
    "create_instant_invite",
    "create_private_threads",
    "create_public_threads",
    "deafen_members",
    "embed_links",
    "kick_members",
    "manage_channels",
    "manage_events",
    "manage_expressions",
    "manage_guild",
    "manage_messages",
    "manage_nicknames",
    "manage_roles",
    "manage_threads",
    "manage_webhooks",
    "mention_everyone",
    "moderate_members",
    "move_members",
    "mute_members",
    "priority_speaker",
    "read_message_history",
    "request_to_speak",
    "send_messages",
    "send_messages_in_threads",
    "send_polls",
    "send_tts_messages",
    "send_voice_messages",
    "speak",
    "stream",
    "use_application_commands",
    "use_embedded_activities",
    "use_external_apps",
    "use_external_emojis",
    "use_external_sounds",
    "use_external_stickers",
    "use_soundboard",
    "use_voice_activation",
    "view_audit_log",
    "view_channel",
    "view_creator_monetization_analytics",
    "view_guild_insights",
}

ADMIN_PERMISSIONS = {"administrator"}

PRIVILEGED_PERMISSIONS = {
    "ban_members",
    "kick_members",
    "manage_channels",
    "manage_events",
    "manage_expressions",
    "manage_guild",
    "manage_messages",
    "manage_nicknames",
    "manage_roles",
    "manage_threads",
    "manage_webhooks",
    "mention_everyone",
    "moderate_members",
    "move_members",
    "mute_members",
    "view_audit_log",
}


def normalize_permission(name: str) -> str:
    normalized = str(name).strip().lower()
    return PERMISSION_ALIASES.get(normalized, normalized)


def normalize_permissions(values) -> list[str]:
    if not values:
        return []
    return sorted({normalize_permission(value) for value in values})
