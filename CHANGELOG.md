# Changelog

## 0.4.0

- `aurateam init` connects a folder in one step, with one confirmation: it creates the project (named after the
  folder itself, made unique among your projects) or links the one you name, writes `.aurateam`, trusts the folder,
  copies the folder's CLAUDE.md and Claude Code memories into the project, fills the project's empty description
  (package metadata, README or CLAUDE.md) and facts (repository without credentials, default branch, folder, app,
  connection date), and sets up the app. `aurateam init --list` shows the projects to pick from.
- The tools work in the session you are in: the MCP bridge looks at the folder's connection for every request and
  tells the app when it changes. No new session is needed after `init`.
- Claude Code: the installer also adds the mail watcher to `~/.claude/settings.json` (merged, safe to repeat; the
  uninstall removes it), so an idle session is woken by new mail.
- Codex: the installer trusts the plugin's hooks itself; you no longer open `/hooks`. If it cannot, it says so.
- The installer's final report lists only what needs you.

## 0.3.0

- `aurateam login` signs you in in the browser: type the code from your terminal in AuraTeam Studio, approve, and
  your own key goes straight into the macOS Keychain. One key per computer. Nothing to create or paste. It expires and can be revoked in Studio. The installer
  signs in the same way. Pasting a Studio key stays available as `aurateam login --paste`.
- Installer: fixed the failure with the Claude program inside the Claude desktop app ("EINVAL: invalid argument,
  kqueue"). The apps' commands now run without a terminal, and if Claude Code's command cannot run or still hits that
  failure, the plugin is registered in Claude Code's settings (a backup is kept; `--uninstall` removes it).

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
