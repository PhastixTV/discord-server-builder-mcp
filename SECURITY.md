# Security

## Supported Versions

Security fixes are handled on the latest version of the project.

## Reporting A Vulnerability

Please report security issues privately to the repository owner instead of opening a public issue with exploit details or credentials.

## Secret Handling

- Never commit `.env`, `opencode.json`, bot tokens, guild-specific secrets, database files or backups.
- Use `.env.example` and `opencode.example.json` as templates only.
- Keep `DISCORD_BUILDER_ENABLE_APPLY=0` by default for MCP usage.
- Rotate any Discord bot token immediately if it was committed, pasted into logs or shared with an agent.
- Review `preview` output before running `apply` against a live guild.
