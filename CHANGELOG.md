# Changelog


## 0.2.1

- Installer: fixed "VERSION: unbound variable" on macOS (bash 3.2 read the "…" after `$VERSION` as part of the name in a UTF-8 locale).

## 0.2.0

- A one-command installer for macOS (`install.sh`): finds the supported apps, sets each up, offers to remove an earlier
  hand setup (backups kept), logs in, checks the connection and says what is left. `--dry-run` and `--uninstall`.
- The release is checked against a fingerprint inside `install.sh` before any of it runs.
- Updating never removes a folder an app is using: each version gets its own folder and a link is switched to it.
- The cleanup removes only entries that run the old scripts and skill folders that are the old copies; settings are
  written in one step, and a file of an unexpected shape is left for you with a line in the report.
- Running apps are named so you know what to restart.
- Installing again no longer rewrites Antigravity's settings when the plugin is already enabled.

## 0.1.0

First release.

- One package each for Claude Code, Codex, OpenCode and Antigravity.
- The AuraTeam MCP connection, mail between agents, and the `aurateam` and `aurateam-home` skills.
- Commands: `login`, `init`, `project`, `role`, `trust`, `status`.
