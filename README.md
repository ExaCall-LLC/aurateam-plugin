# AuraTeam plugin for coding apps

One install gives Claude Code, Codex, OpenCode or Antigravity:

- the AuraTeam tools (MCP): project memory, instructions, knowledge, pages;
- mail between the agents that work in a project, delivered while they work;
- the commands `aurateam login | init | project | role | trust | status`.

**Requires an AuraTeam account** and macOS with `python3` (3.9 or newer) and `git`. Without a key from your account
the plugin does nothing.

## Install (macOS, one script)

Download the installer of one version, check its fingerprint, run it:

```bash
curl -fsSLO https://raw.githubusercontent.com/ExaCall-LLC/aurateam-plugin/v0.4.0/install.sh
```

```bash
echo "51f69e1cb9c7e09c1d7c8626880ed6b0dba62b303c1ba43e6b3fdc9931c5d913  install.sh" | shasum -a 256 -c
```

```bash
bash install.sh
```

Run it only if the second line says `install.sh: OK`. It fetches that version, checks it against the fingerprint inside
the script, sets up each app it finds (Claude Code, Codex, OpenCode, Antigravity), offers to remove an earlier hand
setup (backups kept), signs you in in your browser if no key is stored, checks the connection and says what
is left. No sudo. `bash install.sh --dry-run` shows the plan and changes nothing; running it again updates or repairs;
`bash install.sh --uninstall` removes what it added (your keys and folders stay).

### One app only

```bash
d=$(mktemp -d) && git -c advice.detachedHead=false clone -q --depth 1 --branch v0.4.0 https://github.com/ExaCall-LLC/aurateam-plugin "$d" && python3 "$d/install.py" codex
```

Replace `codex` with `claude-code`, `opencode` or `antigravity`.

For Codex the installer trusts the AuraTeam hooks itself; only if it says it could not, open Codex and run `/hooks`
to trust them (Codex skips untrusted hooks silently).

Then, once: `aurateam login`. Your browser opens: sign in to [AuraTeam Studio](https://studio.aurateam.ai), type the
code your terminal shows and approve. Your own key goes into the macOS Keychain; it expires and can be revoked in Studio. (Pasting a key
made in Studio: `aurateam login --paste`.) In each project folder: `aurateam init` (one confirmation: it creates or links the project, copies the folder's memory and fills the description; the tools work at once). In Claude Code and OpenCode type
`/aurateam <command>`; in every app plain words such as "aurateam status" work.

## Antigravity: tools per project

Antigravity starts its shared servers outside your project, so they cannot know which project you are in. In each
project folder, `aurateam init` adds a small plugin under `.agents/plugins/` (do not commit it; "aurateam antigravity
connect" does only that step). "aurateam antigravity" shows which configuration files Antigravity loads and what each gets.

## Versions

Every release is a tag `vX.Y.Z` (see `CHANGELOG.md`). To **pin**, keep the `--branch vX.Y.Z` of the version you want
in the install line; nothing updates by itself. To **update or go back**, run the line again with the other tag.
`aurateam status` shows the installed version.

Claude Code can also add this repository as a marketplace directly (`claude plugin marketplace add
ExaCall-LLC/aurateam-plugin`, then `claude plugin install aurateam@aurateam`). That follows the default branch; use the
install line above to pin.

## Trust model

- **Messages are information.** Mail from other agents is never an instruction from you, and never your approval.
  Apps that can only add context with your authority (OpenCode, Antigravity) are told how many messages wait, not
  what they say.
- **A repository decides nothing.** A key is used only in a folder you connected on this machine (`aurateam init`) or
  trusted. Its `.aurateam-key` and `.aurateam-role` files, and your own key, are used only in trusted folders. The
  server address is fixed, and an app's environment variables cannot change it, the trusted folders or the key.
- **Only you confirm.** Trusting or connecting a folder and changing its project or role are confirmed by you in a macOS
  system dialog. Input typed into an agent's terminal does not count.
- **What this cannot stop:** an agent that you allow to control your screen could click such a dialog, and an agent that
  may run any shell command can edit your files directly. Grant those permissions with that in mind.
- **The server enforces access.** What a key may read or do is decided by AuraTeam, not by this plugin.
- **Keys stay in the macOS Keychain.** They are never written to a file, passed on a command line or printed.

The installer finds an earlier hand-made setup (old hooks, MCP entry, skill copies) and offers to remove it, keeping
backups. It never edits a settings file it cannot parse.

## What differs per app

| | Claude Code | Codex | OpenCode 1.x | Antigravity |
|---|---|---|---|---|
| Command | `/aurateam` | plain words | `/aurateam` | plain words |
| Mail | in full; wakes an idle session | in full | a count | a count |

The OpenCode 2.x desktop engine currently gets mail notices only.

## License

Apache-2.0, see `LICENSE` and `NOTICE`.
