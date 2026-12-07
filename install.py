#!/usr/bin/env python3
"""Install the AuraTeam plugin into a coding app: ``python3 install.py <claude-code|codex|opencode|antigravity>``.

Run from a copy of the released repository, it places that app's package in ``~/.aurateam/plugin/<app>`` (Antigravity:
its plugin folder), fills in that location, and registers it with the app. Standard library only.
"""

from __future__ import annotations

import copy
import json
import os
import re
import select
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

APPS = ("claude-code", "codex", "opencode", "antigravity")
PLACEHOLDER = "{{AURATEAM_ROOT}}"  # in released packages: where the package ends up on this machine
MARKER = ".aurateam-build"
CODEX_APP = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
CLI_TIMEOUT = 300  # seconds for one command of an app
CLI_LINES_SHOWN = 12  # of what it printed


def destination(app: str) -> Path:
    if app == "antigravity":
        return Path.home() / ".gemini" / "config" / "plugins" / "aurateam"
    return Path(os.environ.get("AURATEAM_HOME") or Path.home() / ".aurateam") / "plugin" / app


VERSIONS = ".versions"  # beside the pointer: one folder per installed version
KEPT_VERSIONS = 3  # an app that is still running keeps using the folder it started from


def stable(target: Path) -> Path:
    """The path written into app settings: the pointer itself, never the version folder behind it."""
    return target.parent.resolve() / target.name


def write_atomic(path: Path, data: str | bytes, mode: int | None = None) -> None:
    """Replace a file in one step (temporary file beside it, then rename), keeping its permissions. A link stays a link:
    what it points to is replaced."""
    real = path.resolve() if path.is_symlink() else path
    if mode is None:
        mode = stat.S_IMODE(real.stat().st_mode) if real.is_file() else 0o644
    handle, temporary = tempfile.mkstemp(prefix=f".{real.name}.", suffix=".tmp", dir=real.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data.encode() if isinstance(data, str) else data)
        os.chmod(temporary, mode)
        os.replace(temporary, real)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def is_ours(target: Path) -> bool:
    if target.is_symlink():
        return Path(os.readlink(target)).parent == stable(target).parent / VERSIONS / target.name
    return not target.exists() or (target.is_dir() and (not any(target.iterdir()) or (target / MARKER).is_file()))


def fill(tree: Path, here: str) -> None:
    """Write the place the package will be used from into it."""
    for path in tree.rglob("*"):
        if path.suffix not in (".json", ".md") or not path.is_file():
            continue
        text = path.read_text()
        if PLACEHOLDER in text:
            value = json.dumps(here)[1:-1] if path.suffix == ".json" else here
            path.write_text(text.replace(PLACEHOLDER, value))


def place(package: Path, target: Path, in_place: bool = False) -> None:
    """Put a released package where it will live, without ever removing a folder an app may be using.

    Normally into a new folder under ``.versions``, with ``target`` switched to it in one step. ``in_place`` (for an
    app that does not follow a linked folder): each file is replaced one by one inside ``target``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if not is_ours(target):
        raise SystemExit(f"{target} exists and is not an AuraTeam package: remove it yourself first.")
    here = str(stable(target))
    if in_place:
        with tempfile.TemporaryDirectory() as temporary:
            staged = Path(temporary) / "package"
            shutil.copytree(package, staged)
            fill(staged, here)
            wanted = {p.relative_to(staged) for p in staged.rglob("*") if p.is_file()}
            for name in sorted(wanted):
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                write_atomic(target / name, (staged / name).read_bytes(), stat.S_IMODE((staged / name).stat().st_mode))
            for old in [p for p in target.rglob("*") if p.is_file() and p.relative_to(target) not in wanted]:
                old.unlink()
        return
    store = stable(target).parent / VERSIONS / target.name
    store.mkdir(parents=True, exist_ok=True)
    new = store / str(time.time_ns())
    shutil.copytree(package, new)
    fill(new, here)
    if target.is_dir() and not target.is_symlink():  # the layout of 0.1.0: kept as an earlier version
        os.rename(target, store / "0")
    pointer = target.parent / f".{target.name}.new-{time.time_ns()}"
    os.symlink(new, pointer)
    os.replace(pointer, target)
    for old in sorted((p for p in store.iterdir() if p != new), key=lambda p: int(p.name))[: 1 - KEPT_VERSIONS]:
        shutil.rmtree(old)


def remove_placed(target: Path) -> None:
    """Take an installed package away, versions and all; a folder that is not ours stays."""
    if not is_ours(target):
        return
    if target.is_symlink():
        target.unlink()
        store = stable(target).parent / VERSIONS / target.name
        shutil.rmtree(store, ignore_errors=True)
        if store.parent.is_dir() and not any(store.parent.iterdir()):
            store.parent.rmdir()
    elif (target / MARKER).is_file():
        shutil.rmtree(target)


def run(*cmd: str, check: bool = True) -> None:
    """Run an app's own command with no terminal: its input is empty and it has no controlling TTY. The ``claude``
    bundled in the Claude desktop app is a Bun program that crashes (``EINVAL ... kqueue``) when its input is
    ``/dev/tty``, which is what ``curl ... | bash`` hands down."""
    print("+", " ".join(cmd), flush=True)
    done = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=CLI_TIMEOUT,
        check=False,
    )
    said = (done.stdout + done.stderr).strip().splitlines()
    for line in said[-CLI_LINES_SHOWN:]:
        print(f"  {line}")
    if check and done.returncode:
        raise subprocess.CalledProcessError(done.returncode, cmd, output=done.stdout, stderr=done.stderr)


# ── Claude Code without its own program ─────────────────────
# What `claude plugin marketplace add` and `plugin install` declare in the user settings. Claude Code installs the
# plugin from them at its next start.

CLAUDE_MARKETPLACE = "aurateam"
CLAUDE_PLUGIN = "aurateam@aurateam"


def is_terminal_crash(error: subprocess.CalledProcessError) -> bool:
    """The known failure of the bundled program: Bun cannot watch the input it was given."""
    said = f"{error.output or ''}\n{error.stderr or ''}"
    return "EINVAL" in said and "kqueue" in said


def claude_settings(home: Path) -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "settings.json"


def claude_sections(path: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """(the settings, their known marketplaces, their enabled plugins); a file of another shape is left alone."""
    data = read_json(path) if path.exists() else {}
    if isinstance(data, dict):
        markets, plugins = data.get("extraKnownMarketplaces", {}), data.get("enabledPlugins", {})
        if isinstance(markets, dict) and isinstance(plugins, dict):
            return data, dict(markets), dict(plugins)
    raise SystemExit(f"{path} has an unexpected shape, so it was NOT changed: add the aurateam plugin by hand.")


def save_claude_settings(path: Path, data: dict[str, Any], markets: dict[str, Any], plugins: dict[str, Any]) -> None:
    for name, section in (("extraKnownMarketplaces", markets), ("enabledPlugins", plugins)):
        if section:
            data[name] = section
        else:
            data.pop(name, None)
    if path.exists():
        print(f"Kept the earlier {path.name} as {backup(path).name}.")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_data(path, data)


def declare_in_claude_settings(home: Path, target: Path) -> None:
    path = claude_settings(home)
    data, markets, plugins = claude_sections(path)
    entry = {"source": {"source": "directory", "path": str(target)}}
    if markets.get(CLAUDE_MARKETPLACE) == entry and plugins.get(CLAUDE_PLUGIN) is True:
        return
    markets[CLAUDE_MARKETPLACE] = entry
    plugins[CLAUDE_PLUGIN] = True
    save_claude_settings(path, data, markets, plugins)


def declared_in_claude_settings(home: Path, target: Path) -> bool:
    _, markets, plugins = claude_sections(claude_settings(home))
    entry = {"source": {"source": "directory", "path": str(target)}}
    return markets.get(CLAUDE_MARKETPLACE) == entry and plugins.get(CLAUDE_PLUGIN) is True


def register_claude_by_settings(home: Path, target: Path) -> None:
    print("Claude Code's own program did not do it: registering the plugin in its settings instead.")
    declare_in_claude_settings(home, target)
    if not declared_in_claude_settings(home, target):
        raise SystemExit(f"The plugin is not in {claude_settings(home)} after writing it: add it by hand.")
    print("Done. Claude Code installs the plugin at its next start.")


def remove_from_claude_settings(home: Path, target: Path) -> None:
    """Take our two entries out, only while the marketplace still points at our package."""
    path = claude_settings(home)
    if not path.exists():
        return
    data, markets, plugins = claude_sections(path)
    entry = markets.get(CLAUDE_MARKETPLACE)
    source = entry.get("source") if isinstance(entry, dict) else None
    if not isinstance(source, dict) or source.get("path") != str(target):
        return
    del markets[CLAUDE_MARKETPLACE]
    plugins.pop(CLAUDE_PLUGIN, None)
    save_claude_settings(path, data, markets, plugins)


# ── The watcher in Claude Code's own settings ───────────────
# A plugin's hooks should run the watcher too, but a session that was not woken by mail showed that nothing
# else can be relied on, so the same two entries are also written into ``settings.json`` (the one place the docs name
# for `asyncRewake`). Only one watcher runs per session (the hook script holds a lock), so both together do no harm.

WATCHER_FLAGS = "--app claude-code --wait --rewake"
WATCHER_EVENTS = (("SessionStart", "startup|resume|clear"), ("Stop", None))


def watcher_command(target: Path) -> str:
    return f'/usr/bin/python3 -I "{stable(target)}/bin/aurateam-inbox-hook" {WATCHER_FLAGS}'


def is_our_watcher(hook: Any) -> bool:
    command = hook.get("command") if isinstance(hook, dict) else None
    return isinstance(command, str) and "aurateam-inbox-hook" in command and command.endswith(WATCHER_FLAGS)


def hook_groups(data: dict[str, Any], event: str) -> list[Any]:
    section = data.get("hooks", {})
    groups = section.get(event, []) if isinstance(section, dict) else None
    if not isinstance(groups, list) or not isinstance(section, dict):
        raise SystemExit("hooks in settings.json have an unexpected shape, so they were NOT changed.")
    return groups


def add_watcher_hook(home: Path, target: Path) -> bool:
    """Merge the watcher into ``~/.claude/settings.json``: never replaces another hook, safe to repeat. True when the
    file changed."""
    path = claude_settings(home)
    data = read_json(path) if path.exists() else {}
    if not isinstance(data, dict):
        raise SystemExit(f"{path} has an unexpected shape, so it was NOT changed.")
    wanted = {"type": "command", "command": watcher_command(target), "timeout": 86400, "asyncRewake": True}
    changed = False
    for event, matcher in WATCHER_EVENTS:
        groups = hook_groups(data, event)
        present = False
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(inner, list):
                continue
            for position, hook in enumerate(inner):
                if is_our_watcher(hook):
                    if hook == wanted and not present:
                        present = True
                    else:  # an older path, or a second copy
                        inner[position] = None
                        changed = True
            inner[:] = [h for h in inner if h is not None]
        if not present:
            group = {"hooks": [dict(wanted)]}
            if matcher:
                group["matcher"] = matcher
            groups.append(group)
            changed = True
        groups[:] = [g for g in groups if not (isinstance(g, dict) and g.get("hooks") == [])]
        data.setdefault("hooks", {})[event] = groups
    if changed:
        if path.exists():
            backup_watcher_settings(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_data(path, data)
    return changed


def remove_watcher_hook(home: Path) -> bool:
    """Take our watcher entries out again (only ours), dropping what that leaves empty. True when the file changed."""
    path = claude_settings(home)
    if not path.exists():
        return False
    data = read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
        return False
    changed = False
    for event, _ in WATCHER_EVENTS:
        groups = hook_groups(data, event)
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if isinstance(inner, list) and any(is_our_watcher(h) for h in inner):
                inner[:] = [h for h in inner if not is_our_watcher(h)]
                changed = True
        groups[:] = [g for g in groups if not (isinstance(g, dict) and g.get("hooks") == [])]
        if not groups:
            data["hooks"].pop(event, None)
    if not changed:
        return False
    if not data["hooks"]:
        del data["hooks"]
    backup_watcher_settings(path)
    write_data(path, data)
    return True


def backup(path: Path, tag: str = "") -> Path:
    """A copy beside the file, never over an earlier one."""
    stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}"
    copy = path.with_name(f"{path.name}.before-aurateam-{tag}{stamp}")
    shutil.copy2(path, copy)
    return copy


def backup_watcher_settings(path: Path) -> None:
    """The settings as they were before a watcher change; only the newest such copy is kept (the earlier ones hold
    nothing the person had that this one does not)."""
    for old in path.parent.glob(f"{path.name}.before-aurateam-watcher-*"):
        old.unlink(missing_ok=True)
    print(f"Kept the earlier {path.name} as {backup(path, 'watcher-').name}.")


def read_json(path: Path) -> Any:
    """A settings file as data. One this cannot read or parse (comments, a typo) is refused and left alone."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"{path} is not plain JSON (comments or an error), so it was NOT changed: edit it by hand."
        ) from exc


def write_data(path: Path, data: Any, mode: int | None = None) -> None:
    write_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", mode)


def enable_antigravity(config: Path) -> None:
    """The plugin's entry in Antigravity's ``config.json``, beside the others (the file is backed up first)."""
    data = read_json(config) if config.exists() else {}
    if not isinstance(data, dict) or not isinstance(data.get("plugins", {}), dict):
        raise SystemExit(
            f"{config} has an unexpected shape, so it was NOT changed: enable the aurateam plugin by hand."
        )
    if data.get("plugins", {}).get("aurateam") == {"enabled": True}:
        return
    if config.exists():
        backup(config)
    data.setdefault("plugins", {})["aurateam"] = {"enabled": True}
    config.parent.mkdir(parents=True, exist_ok=True)
    write_data(config, data)


def opencode_entry_text(package: Path) -> str:
    return f"export {{ default }} from {json.dumps((stable(package) / 'index.js').as_uri())}\n"


def write_opencode_entry(entry: Path, package: Path) -> None:
    text = opencode_entry_text(package)
    if entry.exists() and entry.read_text(errors="replace") == text:
        return
    if entry.exists():
        print(f"Kept the earlier {entry.name} as {backup(entry).name}.")
    write_atomic(entry, text)


# ── The earlier hand setup ──────────────────────────────────
# Only what is recognisably the hand setup is touched: a command that IS one of its two programs, a skill folder that
# IS one of its copies. Everything else, and anything of an unexpected shape, is left alone.

OLD_HOOKS = ("aurateam-inbox-hook", "aurateam-inbox")
OLD_BRIDGE = ("aurateam-mcp",)
HOOK_HINT = ".local/bin/aurateam-inbox"  # only to say "look at this by hand" about a file that cannot be parsed
BRIDGE_HINT = ".local/bin/aurateam-mcp"
# The skill copies it made, and the files each consists of.
OLD_SKILLS = {"aurateam-home": {"SKILL.md"}, "aurateam-connect": {"SKILL.md", "connect.py", "key-helper.sh"}}
SKILL_NAME = re.compile(r"\A---\n(?:(?!---\n).*\n)*?name:[ \t]*[\"']?([A-Za-z0-9_-]+)[\"']?[ \t]*\n")
Found = tuple[str, "Callable[[Path], None] | None"]  # what it is; how to remove it (None: by hand)


def is_old_program(value: Any, home: Path, names: tuple[str, ...]) -> bool:
    """``value`` is exactly the path of one of the old programs (``~`` and ``$HOME`` allowed)."""
    if not isinstance(value, str):
        return False
    for prefix in ("~/", "$HOME/", "${HOME}/"):
        if value.startswith(prefix):
            value = f"{home}/{value[len(prefix) :]}"
    return value in {str(home / ".local" / "bin" / name) for name in names}


def runs_old_hook(command: Any, home: Path) -> bool:
    """A hook's command line whose program is one of the old scripts."""
    if not isinstance(command, str):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    return bool(words) and is_old_program(words[0], home, OLD_HOOKS)


def unique_name(path: Path) -> str:
    """Several apps keep a ``skills`` folder: the backup's name says which one it came from."""
    return "-".join(part.lstrip(".") for part in path.parts[-3:])


def move_away(path: Path) -> Callable[[Path], None]:
    def remove(store: Path) -> None:
        shutil.move(str(path), str(store / unique_name(path)))

    return remove


def strip_entries(data: Any, home: Path) -> Any:
    """Hook settings without the entries that run the old scripts, and without what removing them leaves empty."""
    if isinstance(data, list):
        kept = []
        for item in data:
            if isinstance(item, dict) and runs_old_hook(item.get("command"), home):
                continue
            stripped = strip_entries(item, home)
            if stripped != item and isinstance(item, dict) and item.get("hooks") and not stripped.get("hooks"):
                continue  # a group of old entries only
            kept.append(stripped)
        return kept
    if isinstance(data, dict):
        result = {}
        for name, value in data.items():
            stripped = strip_entries(value, home)
            if stripped == value or stripped not in ([], {}):
                result[name] = stripped
        return result
    return data


def expect(value: Any, kind: type) -> Any:
    if not isinstance(value, kind):
        raise ValueError("unexpected shape")
    return value


def edit_json(path: Path, change: Callable[[Any], Any]) -> Callable[[Path], None]:
    def remove(store: Path) -> None:
        data = read_json(path)
        changed = change(copy.deepcopy(data))
        if changed != data:
            shutil.copy2(path, store / unique_name(path))
            write_data(path, changed)

    return remove


def old_json(path: Path, hint: str, label: str, change: Callable[[Any], Any]) -> list[Found]:
    """An item only if ``change`` would really change this file."""
    if not path.is_file():
        return []
    try:
        raw = path.read_text()
    except (OSError, ValueError):
        return [(f"{path} could not be read: check it by hand", None)]
    try:
        data = json.loads(raw)
    except ValueError:
        return [(f"{label} in {path} (not plain JSON: remove it by hand)", None)] if hint in raw else []
    try:
        changed = change(copy.deepcopy(data))
    except (AttributeError, TypeError, KeyError, ValueError):
        return [(f"{path} has an unexpected shape: check it by hand", None)]
    return [(f"{label} in {path}", edit_json(path, change))] if changed != data else []


def hooks_under_key(home: Path) -> Callable[[Any], Any]:
    """Claude Code and Codex keep hooks under ``hooks``; nothing else of their settings is looked at."""

    def change(data: Any) -> Any:
        expect(data, dict)
        if "hooks" in data:
            data["hooks"] = strip_entries(expect(data["hooks"], dict), home)
        return data

    return change


def whole_hooks_file(home: Path) -> Callable[[Any], Any]:
    return lambda data: strip_entries(expect(data, dict), home)


def without_server(home: Path) -> Callable[[Any], Any]:
    def change(data: Any) -> Any:
        servers = expect(expect(data, dict).get("mcpServers", {}), dict)
        server = servers.get("aurateam")
        if isinstance(server, dict) and is_old_program(server.get("command"), home, OLD_BRIDGE):
            del servers["aurateam"]
        return data

    return change


BASIC = r'"(?:\\.|[^"\\])*"'  # a TOML basic string
LITERAL = r"'[^']*'"
TOML_STRING = re.compile(f"{BASIC}|{LITERAL}")
TOML_HEADER = re.compile(r"^\s*\[\[?\s*([^\[\]]+?)\s*\]\]?\s*(#.*)?$")
TOML_KEY = re.compile(f"{BASIC}|{LITERAL}|[A-Za-z0-9_-]+")
TOML_COMMAND = re.compile(rf"^\s*command\s*=\s*({BASIC}|{LITERAL})\s*(#.*)?$")


def toml_value(quoted: str) -> str:
    if quoted.startswith('"'):
        return str(json.loads(quoted))
    return quoted[1:-1] if quoted.startswith("'") else quoted


def toml_tables(text: str) -> list[tuple[tuple[str, ...], list[str]]]:
    """The file cut into its tables (the first, unnamed one included), each with its lines exactly as written."""
    if '"""' in text or "'''" in text:
        raise ValueError("multi-line strings")
    tables: list[tuple[tuple[str, ...], list[str]]] = [((), [])]
    depth = 0
    for line in text.splitlines(keepends=True):
        header = TOML_HEADER.match(line.rstrip("\r\n")) if depth == 0 else None
        if header:
            keys = tuple(toml_value(key) for key in TOML_KEY.findall(header.group(1)))
            tables.append((keys, [line]))
            continue
        code = TOML_STRING.sub('""', line).split("#")[0]
        depth += code.count("[") + code.count("{") - code.count("]") - code.count("}")
        tables[-1][1].append(line)
    if depth:
        raise ValueError("unbalanced brackets")
    return tables


def without_codex_server(text: str, home: Path) -> str:
    """The file without the ``[mcp_servers.<name>]`` tables (and their sub-tables) whose OWN command is the old
    bridge."""
    tables = toml_tables(text)
    old = set()
    for keys, lines in tables:
        if len(keys) == 2 and keys[0] == "mcp_servers":
            for line in lines[1:]:
                found = TOML_COMMAND.match(line.rstrip("\r\n"))
                if found:
                    value = toml_value(found.group(1))
                    if is_old_program(value, home, OLD_BRIDGE):
                        old.add(keys[1])
    return "".join(
        "".join(lines) for keys, lines in tables if not (keys[:1] == ("mcp_servers",) and keys[1:2] and keys[1] in old)
    )


def codex_server(path: Path, home: Path) -> list[Found]:
    if not path.is_file():
        return []
    try:
        text = path.read_text()
    except (OSError, ValueError):
        return [(f"{path} could not be read: check it by hand", None)]
    try:
        if without_codex_server(text, home) == text:
            return []
    except ValueError:
        unsure = (f"{path} is more than this installer can edit safely: check it by hand", None)
        return [unsure] if BRIDGE_HINT in text else []

    def remove(store: Path) -> None:
        current = path.read_text()
        changed = without_codex_server(current, home)
        if changed != current:
            shutil.copy2(path, store / unique_name(path))
            write_atomic(path, changed)

    return [(f"the old bridge's MCP server in {path}", remove)]


def extra_skill_names(home: Path) -> list[str]:
    """Other skill copies the person's own sync made, named by them in ``~/.aurateam/old-skill-names``."""
    path = home / ".aurateam" / "old-skill-names"
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            return []
        lines = path.read_text().splitlines()
    except (OSError, ValueError):
        return []
    return [x.strip() for x in lines if re.fullmatch(r"[a-z0-9][a-z0-9-]*", x.strip())]


def is_old_copy(folder: Path) -> bool:
    """The folder is that skill: its SKILL.md carries its name and, for ours, it holds nothing the copy never had."""
    try:
        name = SKILL_NAME.match((folder / "SKILL.md").read_text())
        if not name or name.group(1) != folder.name:
            return False
        known = OLD_SKILLS.get(folder.name)
        if known is None:
            return True
        extra = {
            p.name for p in folder.iterdir() if p.name not in (".DS_Store", "__pycache__") and ".bak" not in p.name
        }
        return extra <= known
    except (OSError, ValueError):
        return False


def skills(folder: Path, names: list[str], kept_because: str | None = None) -> list[Found]:
    found: list[Found] = []
    for name in names:
        skill = folder / name
        if not skill.is_dir():
            continue
        if not is_old_copy(skill):
            found.append((f"{skill} (does not look like the old copy: left alone)", None))
        elif kept_because:
            found.append((f"{skill} ({kept_because})", None))
        else:
            found.append((f"the old skill copy {skill}", move_away(skill)))
    return found


def opencode_server(home: Path, desktop: bool) -> list[Found]:
    """The old bridge in OpenCode's own MCP settings. With the desktop app, which gets no MCP server from the plugin,
    the entry is pointed at the plugin's bridge instead of removed."""
    bridge = str(home / ".aurateam" / "plugin" / "opencode" / "bin" / "aurateam-mcp")

    def change(data: Any) -> Any:
        servers = expect(expect(data, dict).get("mcp", {}), dict)
        server = servers.get("aurateam")
        command = server.get("command") if isinstance(server, dict) else None
        if isinstance(command, list) and command and is_old_program(command[0], home, OLD_BRIDGE):
            if desktop:
                servers["aurateam"]["command"] = ["/usr/bin/python3", "-I", bridge]
            else:
                del servers["aurateam"]
        return data

    what = "the old bridge in OpenCode's aurateam MCP entry" + (" (to be pointed at the plugin's)" if desktop else "")
    found: list[Found] = []
    for name in ("opencode.json", "opencode.jsonc"):
        found += old_json(home / ".config" / "opencode" / name, BRIDGE_HINT, what, change)
    return found


def hand_setup(app: str, home: Path, desktop_opencode: bool = True) -> list[Found]:
    """What the earlier hand setup left for ``app``: running it beside the plugin shows mail twice. With the OpenCode
    desktop app (``desktop_opencode``), the skill copies it reads stay."""
    still = "kept: the OpenCode desktop app still needs it" if desktop_opencode else None
    copies = [*OLD_SKILLS, *extra_skill_names(home)]
    hooks = "the old inbox hooks"
    found: list[Found] = []
    if app == "claude-code":
        found += old_json(home / ".claude" / "settings.json", HOOK_HINT, hooks, hooks_under_key(home))
        found += skills(home / ".claude" / "skills", ["aurateam-home"])
        connect = home / ".claude" / "skills" / "aurateam-connect"
        if connect.is_dir():
            found.append((f"{connect}: remove by hand after the folders' .mcp.json entries (they run it)", None))
    elif app == "codex":
        found += old_json(home / ".codex" / "hooks.json", HOOK_HINT, hooks, hooks_under_key(home))
        found += codex_server(home / ".codex" / "config.toml", home)
        found += skills(home / ".codex" / "skills", copies)
        found += skills(home / ".agents" / "skills", copies, still)
    elif app == "opencode":
        old = home / ".config" / "opencode" / "plugins" / "aurateam-inbox.js"
        if old.is_file():
            found.append((f"the old plugin {old}", move_away(old)))
        found += opencode_server(home, desktop_opencode)
        found += skills(home / ".config" / "opencode" / "skills", copies, still)
    else:
        found += old_json(home / ".gemini" / "config" / "hooks.json", HOOK_HINT, hooks, whole_hooks_file(home))
        seen: set[Path] = set()
        for where in (home / ".gemini" / "config", home / ".gemini" / "antigravity"):
            config = (where / "mcp_config.json").resolve()  # one is often a link to the other
            if config not in seen:
                seen.add(config)
                found += old_json(config, BRIDGE_HINT, "the old aurateam MCP server", without_server(home))
        found += skills(home / ".gemini" / "antigravity" / "skills", copies)
    return found


def apply_removals(found: list[Found], store: Path) -> list[str]:
    """Remove each item; one that fails is reported and the others still go."""
    problems = []
    for label, remove in found:
        if remove:
            try:
                remove(store)
            except (Exception, SystemExit) as exc:  # whatever one file does, the run goes on
                problems.append(f"{label}: could not be removed ({type(exc).__name__}); check it by hand")
    return problems


def backup_folder(home: Path) -> Path:
    store = home / ".aurateam" / f"backup-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}"
    store.mkdir(parents=True, mode=0o700)
    return store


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


ANTIGRAVITY_WARNING = (
    " The plugin is not proven inside Antigravity yet: keep the old setup until you have seen it work."
)


def offer_cleanup(app: str, home: Path, ask: Callable[[str], bool] = ask_person) -> None:
    found = hand_setup(app, home)
    if not found:
        return
    print("The earlier hand setup is still here:")
    for label, _ in found:
        print(f"  - {label}")
    removable = [item for item in found if item[1]]
    warning = ANTIGRAVITY_WARNING if app == "antigravity" else ""
    if not removable or not ask(f"Remove what can be removed safely (backups are kept)?{warning}"):
        print("Nothing of it was removed. Run the install again to be asked, or remove it by hand.")
        return
    store = backup_folder(home)
    for problem in apply_removals(removable, store):
        print(f"  {problem}")
    print(f"Done; backups are in {store}.")


def register(
    app: str, target: Path, program: str | None = None, home: Path | None = None, offer: bool = True
) -> dict[str, bool]:
    """Tell the app about the package at ``target`` (``program``: the app's own command). Returns what an uninstall
    has to know about how it was done."""
    home = home or Path.home()
    notes: dict[str, bool] = {}
    if offer:
        offer_cleanup(app, home)
    if app == "claude-code":
        claude = program or "claude"
        try:
            run(claude, "plugin", "marketplace", "remove", CLAUDE_MARKETPLACE, check=False)
            run(claude, "plugin", "marketplace", "add", str(target))
            run(claude, "plugin", "install", CLAUDE_PLUGIN)
        except subprocess.CalledProcessError as exc:
            if not is_terminal_crash(exc):  # a refusal of its own (a policy, a bad package) is not worked around
                raise SystemExit(
                    f"Claude Code's own command failed (exit {exc.returncode}); its message is above. "
                    "Its settings were not changed by this installer."
                ) from exc
            register_claude_by_settings(home, target)
            notes["claude_settings_fallback"] = True
        except (OSError, subprocess.TimeoutExpired):  # it cannot be started, or never finishes
            register_claude_by_settings(home, target)
            notes["claude_settings_fallback"] = True
        try:  # an extra: a settings file it cannot change leaves the plugin installed and the run going
            if add_watcher_hook(home, target):
                notes["claude_watcher_hook"] = True
                print("Added the mail watcher to Claude Code's settings (idle sessions are woken by new mail).")
        except (SystemExit, OSError) as exc:
            print(f"The mail watcher was not added to Claude Code's settings: {exc}")
    elif app == "codex":
        codex = program or shutil.which("codex") or CODEX_APP
        run(codex, "plugin", "remove", "aurateam@aurateam", check=False)
        run(codex, "plugin", "marketplace", "remove", "aurateam", check=False)
        run(codex, "plugin", "marketplace", "add", str(target))
        run(codex, "plugin", "add", "aurateam@aurateam")
        left = trust_codex_hooks(codex, home, target=target)
        if left:
            print(left)
            notes["codex_hooks_untrusted"] = True
        else:
            print("Trusted the AuraTeam hooks in Codex.")
    elif app == "opencode":
        config = home / ".config" / "opencode" / "plugins"
        config.mkdir(parents=True, exist_ok=True)
        entry = config / "aurateam.js"
        write_opencode_entry(entry, target)
        print(f"Wrote {entry}. Restart OpenCode.")
    else:
        enable_antigravity(home / ".gemini" / "config" / "config.json")
        cli = target / "bin" / "aurateam"
        print(f"Installed into {target}. Antigravity picks a new plugin up without a restart.")
        print("Its AuraTeam tools are added per project by `aurateam init` in that folder. To check what it loads:")
        print(f'  /usr/bin/python3 -I "{cli}" antigravity')
    return notes


# ── Codex: trust the plugin's hooks without the /hooks screen ──
# Codex skips a hook until its hash is trusted. Its app-server lists the hooks (with the hash they have now) and writes
# config like the /hooks screen does; only hooks of THIS plugin are trusted, and only the ones listed as untrusted or
# changed. Anything that goes wrong leaves the person the old step (`/hooks`).

CODEX_PLUGIN_ID = "aurateam@aurateam"
RPC_SECONDS = 30


class AppServer:
    """A JSON-RPC conversation with ``codex app-server`` over its stdin and stdout. Lines are read from the raw pipe
    with our own buffer: a second line that arrived with the first is never missed."""

    def __init__(self, program: str, home: Path, seconds: float = RPC_SECONDS) -> None:
        self.seconds = seconds
        env = {**os.environ, "HOME": str(home)}
        self.process = subprocess.Popen(
            [program, "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        self.next_id = 0
        self.buffer = b""

    def read_line(self, deadline: float) -> bytes | None:
        """The next complete line, or None at the end of the output or the deadline."""
        assert self.process.stdout is not None
        fd = self.process.stdout.fileno()
        while b"\n" not in self.buffer:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                return None
            chunk = os.read(fd, 65536)
            if not chunk:
                return None
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\n")
        return line

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        assert self.process.stdin is not None
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()
        deadline = time.monotonic() + self.seconds
        while (line := self.read_line(deadline)) is not None:
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if isinstance(reply, dict) and reply.get("id") == self.next_id:
                if "error" in reply:
                    raise RuntimeError(str(reply["error"])[:200])
                return reply.get("result")
        raise RuntimeError(f"no answer to {method}")

    def close(self) -> None:
        self.process.kill()
        self.process.wait()


def hooks_to_trust(listing: Any, target: Path | None = None) -> list[dict[str, Any]]:
    """Our plugin's hooks that Codex would still skip: allowlist by plugin id, trust status and, when the install
    place is known, a command that runs OUR installed script (a same-named plugin from elsewhere is not trusted)."""
    wanted = []
    for entry in (listing or {}).get("data", []):
        for hook in entry.get("hooks", []):
            if (
                hook.get("pluginId") == CODEX_PLUGIN_ID
                and hook.get("source") == "plugin"
                and hook.get("handlerType") == "command"
                and hook.get("trustStatus") in ("untrusted", "modified")
                and hook.get("key")
                and hook.get("currentHash")
                and (target is None or hook.get("command") == codex_command(target))
            ):
                wanted.append(hook)
    return wanted


def codex_command(target: Path) -> str:
    """The command the Codex package runs for each event (checked against ``hooks/list`` of Codex 0.173)."""
    return f'/usr/bin/python3 -I "{stable(target)}/plugins/aurateam/bin/aurateam-inbox-hook" --app codex'


def toml_key(part: str) -> str:
    return json.dumps(part)


def trust_codex_hooks(
    program: str, home: Path, server: Any = None, seconds: float = RPC_SECONDS, target: Path | None = None
) -> str:
    """Trust the AuraTeam hooks in Codex. Returns what is left for the person: "" when all are trusted."""
    own = server is None
    try:
        server = server or AppServer(program, home, seconds)
        if own:
            server.call(
                "initialize", {"clientInfo": {"name": "aurateam-installer", "version": "1"}, "capabilities": None}
            )
        pending = hooks_to_trust(server.call("hooks/list", {"cwds": [str(home)]}), target)
        if pending:
            edits = [
                {
                    "keyPath": f"hooks.state.{toml_key(h['key'])}.trusted_hash",
                    "mergeStrategy": "replace",
                    "value": h["currentHash"],
                }
                for h in pending
            ]
            server.call("config/batchWrite", {"edits": edits, "reloadUserConfig": True})
        left = hooks_to_trust(server.call("hooks/list", {"cwds": [str(home)]}))  # any of the plugin's, ours or not
        return (
            ""
            if not left
            else f"{len(left)} AuraTeam hooks are still untrusted: open codex, run /hooks and trust them."
        )
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        return (
            f"Codex hooks could not be trusted by the installer ({type(exc).__name__}): "
            "open codex, run /hooks and trust them."
        )
    finally:
        if own and server is not None:
            server.close()


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in APPS:
        print(f"usage: install.py <{'|'.join(APPS)}>", file=sys.stderr)
        return 2
    app = argv[0]
    package = Path(__file__).resolve().parent / app
    if not package.is_dir():
        raise SystemExit("Run this from a copy of the released plugin repository.")
    target = destination(app)
    place(package, target, in_place=app == "antigravity")
    register(app, target)
    print("Next: `aurateam login` once, then `aurateam init` in a project folder (an AuraTeam account is required).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
