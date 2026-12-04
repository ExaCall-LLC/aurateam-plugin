#!/usr/bin/env python3
"""Install the AuraTeam plugin into a coding app: ``python3 install.py <claude-code|codex|opencode|antigravity>``.

Run from a copy of the released repository, it places that app's package in ``~/.aurateam/plugin/<app>`` (Antigravity:
its plugin folder), fills in that location, and registers it with the app. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

APPS = ("claude-code", "codex", "opencode", "antigravity")
PLACEHOLDER = "{{AURATEAM_ROOT}}"  # in released packages: where the package ends up on this machine
MARKER = ".aurateam-build"
CODEX_APP = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"


def destination(app: str) -> Path:
    if app == "antigravity":
        return Path.home() / ".gemini" / "config" / "plugins" / "aurateam"
    return Path(os.environ.get("AURATEAM_HOME") or Path.home() / ".aurateam") / "plugin" / app


def place(package: Path, target: Path) -> None:
    """Copy a released package to where it will live and write that path into it."""
    if target.exists() and any(target.iterdir()):
        if not (target / MARKER).is_file():
            raise SystemExit(f"{target} exists and is not an AuraTeam package: remove it yourself first.")
        shutil.rmtree(target)
    shutil.copytree(package, target, dirs_exist_ok=True)
    here = str(target.resolve())
    for path in target.rglob("*"):
        if path.suffix not in (".json", ".md") or not path.is_file():
            continue
        text = path.read_text()
        if PLACEHOLDER in text:
            value = json.dumps(here)[1:-1] if path.suffix == ".json" else here
            path.write_text(text.replace(PLACEHOLDER, value))


def run(*cmd: str, check: bool = True) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=check)


def backup(path: Path) -> Path:
    """A copy beside the file, never over an earlier one."""
    copy = path.with_name(f"{path.name}.before-aurateam-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}")
    shutil.copy2(path, copy)
    return copy


def read_json(path: Path) -> Any:
    """A settings file as data. One this cannot parse (comments, a typo) is refused and left alone."""
    try:
        return json.loads(path.read_text())
    except ValueError as exc:
        raise SystemExit(
            f"{path} is not plain JSON (comments or an error), so it was NOT changed: edit it by hand."
        ) from exc


def write_data(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def enable_antigravity(config: Path) -> None:
    """The plugin's entry in Antigravity's ``config.json``, beside the others (the file is backed up first)."""
    data = read_json(config) if config.exists() else {}
    if not isinstance(data, dict) or not isinstance(data.get("plugins", {}), dict):
        raise SystemExit(
            f"{config} has an unexpected shape, so it was NOT changed: enable the aurateam plugin by hand."
        )
    if config.exists():
        backup(config)
    data.setdefault("plugins", {})["aurateam"] = {"enabled": True}
    config.parent.mkdir(parents=True, exist_ok=True)
    write_data(config, data)


def write_opencode_entry(entry: Path, package: Path) -> None:
    text = f"export {{ default }} from {json.dumps((package / 'index.js').resolve().as_uri())}\n"
    if entry.exists() and entry.read_text() != text:
        print(f"Kept the earlier {entry.name} as {backup(entry).name}.")
    entry.write_text(text)


# ── The earlier hand setup ──────────────────────────────────

OLD_HOOK = "/.local/bin/aurateam-inbox"
OLD_BRIDGE = "/.local/bin/aurateam-mcp"
Found = tuple[str, "Callable[[Path], None] | None"]  # what it is; how to remove it (None: by hand)


def move_away(path: Path) -> Callable[[Path], None]:
    def remove(store: Path) -> None:
        shutil.move(str(path), str(store / f"{path.parent.name}-{path.name}"))

    return remove


def strip_hooks(data: Any) -> Any:
    """The same settings without the entries that run the old scripts, and without what that leaves empty."""
    if isinstance(data, list):
        kept = []
        for item in data:
            if isinstance(item, dict) and OLD_HOOK in str(item.get("command", "")):
                continue
            stripped = strip_hooks(item)
            if isinstance(item, dict) and item.get("hooks") and not stripped.get("hooks"):
                continue  # a group of old entries only
            kept.append(stripped)
        return kept
    if isinstance(data, dict):
        result = {}
        for name, value in data.items():
            stripped = strip_hooks(value)
            if not (value and stripped in ([], {})):
                result[name] = stripped
        return result
    return data


def edit_json(path: Path, change: Callable[[Any], Any]) -> Callable[[Path], None]:
    def remove(store: Path) -> None:
        shutil.copy2(path, store / f"{path.parent.name}-{path.name}")
        write_data(path, change(read_json(path)))

    return remove


def old_json(path: Path, marker: str, label: str, change: Callable[[Any], Any]) -> list[Found]:
    if not path.is_file() or marker not in path.read_text(errors="replace"):
        return []
    try:
        json.loads(path.read_text())
    except ValueError:
        return [(f"{label} in {path} (not plain JSON: remove it by hand)", None)]
    return [(f"{label} in {path}", edit_json(path, change))]


def without_server(data: Any) -> Any:
    if OLD_BRIDGE in str(data.get("mcpServers", {}).get("aurateam", "")):
        del data["mcpServers"]["aurateam"]
    return data


def codex_server(path: Path) -> list[Found]:
    table = re.compile(r"^\[mcp_servers\.aurateam(\.[^\]]*)?\]\s*$")
    if not path.is_file() or OLD_BRIDGE not in path.read_text(errors="replace"):
        return []

    def remove(store: Path) -> None:
        shutil.copy2(path, store / "codex-config.toml")
        kept, skipping = [], False
        for line in path.read_text().splitlines(keepends=True):
            if line.startswith("["):
                skipping = bool(table.match(line.rstrip("\n")))
            if not skipping:
                kept.append(line)
        path.write_text("".join(kept))

    return [(f"the old aurateam MCP server in {path}", remove)]


def hand_setup(app: str, home: Path) -> list[Found]:
    """What the earlier hand setup left for ``app``: running it beside the plugin shows mail twice."""
    found: list[Found] = []
    if app == "claude-code":
        found += old_json(home / ".claude" / "settings.json", OLD_HOOK, "the old inbox hooks", strip_hooks)
        skill = home / ".claude" / "skills" / "aurateam-home"
        if skill.is_dir():
            found.append((f"the old skill copy {skill}", move_away(skill)))
        connect = home / ".claude" / "skills" / "aurateam-connect"
        if connect.is_dir():
            found.append((f"{connect}: remove by hand after the folders' .mcp.json entries (they run it)", None))
    elif app == "codex":
        found += old_json(home / ".codex" / "hooks.json", OLD_HOOK, "the old inbox hooks", strip_hooks)
        found += codex_server(home / ".codex" / "config.toml")
        for skill in sorted((home / ".agents" / "skills").glob("aurateam-*")):
            found.append((f"{skill}: shared with OpenCode, remove by hand when nothing else uses it", None))
    elif app == "opencode":
        old = home / ".config" / "opencode" / "plugins" / "aurateam-inbox.js"
        if old.is_file():
            found.append((f"the old plugin {old}", move_away(old)))
    else:
        working = old_json(home / ".gemini" / "config" / "hooks.json", OLD_HOOK, "the old inbox hooks", strip_hooks)
        for where in (home / ".gemini" / "config", home / ".gemini" / "antigravity"):
            working += old_json(where / "mcp_config.json", OLD_BRIDGE, "the old aurateam MCP server", without_server)
        for skill in sorted((home / ".gemini" / "antigravity" / "skills").glob("aurateam-*")):
            working.append((f"the old skill copy {skill}", None))
        # The plugin is not yet proven inside Antigravity: nothing that works there is removed for the person.
        found += [
            (f"{label}: remove by hand after you have seen the plugin work in the app", None) for label, _ in working
        ]
    return found


def ask_person(question: str) -> bool:
    """The person's yes: on macOS a system dialog (an agent's terminal cannot be told from theirs); elsewhere their own
    terminal. No answer is a no."""
    if sys.platform == "darwin":
        script = """on run argv
  display dialog (item 1 of argv) with title "AuraTeam" buttons {"Keep", "Remove"} ¬
    default button "Keep" giving up after 120
  if button returned of result is not "Remove" then error number -128
end run"""
        done = subprocess.run(["/usr/bin/osascript", "-e", script, question], capture_output=True, check=False)
        return done.returncode == 0
    if any(os.environ.get(n) for n in ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SANDBOX", "OPENCODE")):
        return False
    try:
        with open("/dev/tty", "w") as out:
            out.write(f"{question} [y/N] ")
        with open("/dev/tty") as answer:
            return answer.readline().strip().lower() in ("y", "yes")
    except OSError:
        return False


def offer_cleanup(app: str, home: Path, ask: Callable[[str], bool] = ask_person) -> None:
    found = hand_setup(app, home)
    if not found:
        return
    print("The earlier hand setup is still here:")
    for label, _ in found:
        print(f"  - {label}")
    removable = [remove for _, remove in found if remove]
    if not removable or not ask("Remove what can be removed safely (backups are kept)?"):
        print("Nothing of it was removed. Run the install again to be asked, or remove it by hand.")
        return
    store = home / ".aurateam" / f"backup-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}"
    store.mkdir(parents=True, mode=0o700)
    for remove in removable:
        remove(store)
    print(f"Removed; backups are in {store}.")


def register(app: str, target: Path) -> None:
    """Tell the app about the package at ``target``."""
    offer_cleanup(app, Path.home())
    if app == "claude-code":
        run("claude", "plugin", "marketplace", "remove", "aurateam", check=False)
        run("claude", "plugin", "marketplace", "add", str(target))
        run("claude", "plugin", "install", "aurateam@aurateam")
    elif app == "codex":
        codex = shutil.which("codex") or CODEX_APP
        run(codex, "plugin", "remove", "aurateam@aurateam", check=False)
        run(codex, "plugin", "marketplace", "remove", "aurateam", check=False)
        run(codex, "plugin", "marketplace", "add", str(target))
        run(codex, "plugin", "add", "aurateam@aurateam")
        print("Now open codex, run /hooks and trust the AuraTeam hooks.")
    elif app == "opencode":
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode" / "plugins"
        config.mkdir(parents=True, exist_ok=True)
        entry = config / "aurateam.js"
        write_opencode_entry(entry, target)
        print(f"Wrote {entry}. Restart OpenCode.")
    else:
        enable_antigravity(Path.home() / ".gemini" / "config" / "config.json")
        cli = target / "bin" / "aurateam"
        print(f"Installed into {target}. Antigravity picks a new plugin up without a restart.")
        print("Its AuraTeam tools are added per project: in each connected folder run")
        print(f'  /usr/bin/python3 -I "{cli}" antigravity connect')
        print(f'Check what Antigravity will load:\n  /usr/bin/python3 -I "{cli}" antigravity')


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in APPS:
        print(f"usage: install.py <{'|'.join(APPS)}>", file=sys.stderr)
        return 2
    app = argv[0]
    package = Path(__file__).resolve().parent / app
    if not package.is_dir():
        raise SystemExit("Run this from a copy of the released plugin repository.")
    target = destination(app)
    place(package, target)
    register(app, target)
    print("Next: `aurateam login` once, then `aurateam init` in a project folder (an AuraTeam account is required).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
