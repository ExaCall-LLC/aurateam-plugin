#!/usr/bin/python3 -I
"""What ``install.sh`` runs: find the coding apps on this Mac, set each up with the AuraTeam plugin, clear away the
earlier hand setup (asked first, backups kept), log in, check the connection and say what is left.

``--dry-run`` prints the plan and changes nothing. ``--uninstall`` removes what an earlier run added, as recorded in
``~/.aurateam/install-state.json``. Safe to run again: that updates or repairs. Standard library only.
"""

from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
PYTHON = "/usr/bin/python3"
NAMES = {"claude-code": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "antigravity": "Antigravity"}


def load(name: str, path: Path) -> Any:
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# In a release ``install.py`` is beside this file; in the source tree it is ``../installer.py``.
installer = load(
    "aurateam_installer", HERE / "install.py" if (HERE / "install.py").is_file() else HERE.parent / "installer.py"
)


def process_list() -> list[str]:
    try:
        done = subprocess.run(["/bin/ps", "-axo", "command="], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    return done.stdout.splitlines()


# How each app's running processes look.
RUNNING = {
    "claude-code": r"/Claude\.app/Contents/MacOS/Claude(\s|$)|(^|/)claude(\s|$)",
    "codex": r"/(ChatGPT|Codex)\.app/Contents/MacOS/(ChatGPT|Codex)(\s|$)|(^|/)codex(\s|$)",
    "opencode": r"/OpenCode\.app/Contents/MacOS/OpenCode(\s|$)|(^|/)opencode(-cli)?(\s|$)",
    "antigravity": r"/Antigravity\.app/Contents/MacOS/Antigravity(\s|$)",
}


def running_apps(mac: Mac, apps: list[str]) -> list[str]:
    commands = mac.processes()
    return [app for app in apps if any(re.search(RUNNING[app], command) for command in commands)]


class Mac:
    """Where to look: the person's home, the applications folder, the search path and what is running."""

    def __init__(
        self,
        home: Path | None = None,
        applications: Path | None = None,
        path: str | None = None,
        processes: Callable[[], list[str]] = process_list,
    ) -> None:
        self.home = home or Path.home()
        self.applications = applications or Path(os.environ.get("AURATEAM_APPLICATIONS_DIR") or "/Applications")
        self.path = os.environ.get("PATH", "") if path is None else path
        self.processes = processes

    def which(self, name: str, *others: Path) -> str | None:
        found = shutil.which(name, path=self.path) if self.path else None
        if found:
            return found
        return next((str(p) for p in others if p.is_file() and os.access(p, os.X_OK)), None)


def find_apps(mac: Mac) -> dict[str, tuple[str | None, str]]:
    """app -> (the program that sets it up, or None when it is skipped; what was found)."""
    support = mac.home / "Library" / "Application Support" / "Claude" / "claude-code"
    # <version>/<build>/claude.app (as Claude.app 2.1.330 keeps it), or without the build folder; the newest first.
    programs = [
        *support.glob("*/*/claude.app/Contents/MacOS/claude"),
        *support.glob("*/claude.app/Contents/MacOS/claude"),
    ]
    bundled = sorted(programs, key=lambda p: p.stat().st_mtime, reverse=True)
    claude = mac.which("claude", mac.home / ".local" / "bin" / "claude", *bundled)
    codex = mac.which(
        "codex",
        mac.applications / "ChatGPT.app" / "Contents" / "Resources" / "codex-cli" / "bin" / "codex",
        mac.applications / "Codex.app" / "Contents" / "Resources" / "codex-cli" / "bin" / "codex",
    )
    opencode = mac.which(
        "opencode",
        mac.home / ".opencode" / "bin" / "opencode",
        mac.applications / "OpenCode.app" / "Contents" / "Resources" / "opencode-cli",
    )
    antigravity = mac.applications / "Antigravity.app"
    claude_app = (mac.applications / "Claude.app").is_dir()
    return {
        "claude-code": (
            claude,
            claude
            or ("Claude.app found, but no claude program yet: open its Code tab once" if claude_app else "not found"),
        ),
        "codex": (codex, codex or "not found"),
        "opencode": (opencode, opencode or "not found"),
        "antigravity": (str(antigravity), str(antigravity)) if antigravity.is_dir() else (None, "not found"),
    }


def destination(mac: Mac, app: str) -> Path:
    if app == "antigravity":
        return mac.home / ".gemini" / "config" / "plugins" / "aurateam"
    return mac.home / ".aurateam" / "plugin" / app


def bin_dir(app: str, target: Path) -> Path:
    return target / "plugins" / "aurateam" / "bin" if app in ("claude-code", "codex") else target / "bin"


def opencode_entry(mac: Mac) -> Path:
    return mac.home / ".config" / "opencode" / "plugins" / "aurateam.js"


def antigravity_config(mac: Mac) -> Path:
    return mac.home / ".gemini" / "config" / "config.json"


# ── What was added, so that it can be taken away ────────────


def state_file(mac: Mac) -> Path:
    return mac.home / ".aurateam" / "install-state.json"


def load_state(mac: Mac) -> dict[str, Any]:
    path = state_file(mac)
    if not path.exists():
        return {}
    try:
        data = installer.read_json(path)
        if isinstance(data, dict) and all(isinstance(v, dict) for v in data.values()):
            return dict(data)
    except SystemExit:
        pass
    print(f"{path} is damaged: kept as {installer.backup(path).name}; starting a new record.")
    return {}


def save_state(mac: Mac, state: dict[str, Any]) -> None:
    path = state_file(mac)
    if not state:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    installer.write_data(path, state, 0o600)


def antigravity_has_entry(mac: Mac) -> bool:
    config = antigravity_config(mac)
    if not config.exists():
        return False
    data = installer.read_json(config)
    plugins = data.get("plugins") if isinstance(data, dict) else None
    return isinstance(plugins, dict) and "aurateam" in plugins


# ── The earlier hand setup ──────────────────────────────────


def cleanup(mac: Mac, apps: list[str], ask: Callable[[str], bool]) -> list[str]:
    """Show what the hand setup left for the apps being set up and remove it on the person's yes, app by app.
    Returns what is left for the person."""
    keep_shared = (mac.applications / "OpenCode.app").is_dir()
    left: list[str] = []
    for app in apps:
        try:
            found = installer.hand_setup(app, mac.home, desktop_opencode=keep_shared)
        except (Exception, SystemExit) as exc:  # one app's odd files must not stop the others
            left.append(f"{NAMES[app]}: its earlier setup could not be examined ({type(exc).__name__})")
            continue
        if not found:
            continue
        print(f"\nEarlier hand setup of {NAMES[app]}:")
        for label, remove in found:
            print(f"  - {label}{'' if remove else '  [left in place]'}")
        removable = [item for item in found if item[1]]
        left += [label for label, remove in found if not remove]
        warning = ""
        if app == "antigravity":
            warning = installer.ANTIGRAVITY_WARNING
        if removable and ask(f"Remove the earlier AuraTeam hand setup of {NAMES[app]}? Backups are kept.{warning}"):
            store = installer.backup_folder(mac.home)
            left += installer.apply_removals(removable, store)
            print(f"  done; backups in {store}")
        else:
            left += [label for label, _ in removable]
    return left


# ── Key and checks ──────────────────────────────────────────


def has_key(bins: Path) -> bool:
    hook = load("aurateam_hook_check", bins / "aurateam-inbox-hook")
    return hook.user_key() is not None


def login(bins: Path) -> bool:
    """The plugin's own command: it opens the browser, the person approves, and the key goes into the Keychain.
    Nothing is typed or shown here."""
    sys.stdout.flush()
    command = [PYTHON, "-I", str(bins / "aurateam"), "login"]
    return subprocess.run(command, stdin=subprocess.DEVNULL, check=False).returncode == 0


def whoami(bins: Path) -> str:
    """Ask AuraTeam who this key is, through the bridge the apps use. Nothing of the answer but success is shown."""
    hook = load("aurateam_hook_whoami", bins / "aurateam-inbox-hook")
    bridge = load("aurateam_bridge_whoami", bins / "aurateam-mcp")
    found = hook.user_key()
    if not found:
        return "no key yet"
    server = bridge.Bridge()
    server.key = found[1]  # the person's own key, whatever folder the installer runs in
    replies: list[Any] = []
    server.write = replies.append
    version = {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "installer", "version": "1"}}
    server.forward({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": version})
    server.forward({"jsonrpc": "2.0", "method": "notifications/initialized"})
    server.forward({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}})
    answer: dict[str, Any] = next((r for r in replies if r.get("id") == 2), {})
    result = answer.get("result")
    if isinstance(result, dict) and not result.get("isError"):
        return f"ok (key {found[0]})"
    error = answer.get("error")
    return f"FAILED: {error.get('message', 'refused') if isinstance(error, dict) else 'AuraTeam refused the key'}"


def antigravity_check(bins: Path) -> None:
    """Which configuration Antigravity loads here."""
    print()
    sys.stdout.flush()
    subprocess.run([PYTHON, "-I", str(bins / "aurateam"), "antigravity", "check"], check=False)


# ── Install and uninstall ───────────────────────────────────


def plan(mac: Mac) -> None:
    print("Dry run: nothing is changed.\n")
    apps = find_apps(mac)
    for app, (program, said) in apps.items():
        print(f"  {NAMES[app]}: " + (f"set up in {destination(mac, app)}  ({said})" if program else f"skip ({said})"))
    keep_shared = (mac.applications / "OpenCode.app").is_dir()
    for app, (program, _) in apps.items():
        found = installer.hand_setup(app, mac.home, desktop_opencode=keep_shared) if program else []
        if found:
            print(f"\nEarlier hand setup of {NAMES[app]} (you would be asked; backups kept):")
            for label, remove in found:
                print(f"  - {label}{'' if remove else '  [left in place]'}")
    if any(program for program, _ in apps.values()):
        print("\nThen: `aurateam login` unless a key is already stored, and a connection check.")


def install(mac: Mac, ask: Callable[[str], bool]) -> int:
    apps = find_apps(mac)
    chosen = [app for app, (program, _) in apps.items() if program]
    for app, (program, said) in apps.items():
        if not program:
            print(f"Skipping {NAMES[app]}: {said}.")
    if not chosen:
        print("No supported app found: nothing to do.")
        return 1
    for app in running_apps(mac, chosen):
        print(f"Note: {NAMES[app]} is running: it keeps the old version until you restart it.")
    state = load_state(mac)
    done: list[str] = []
    failed: list[str] = []
    for app in chosen:
        print(f"\nSetting up {NAMES[app]}…")
        target = destination(mac, app)
        try:
            record = dict(state.get(app) or {})
            if app == "antigravity":
                record.setdefault(
                    "added_config_entry", not antigravity_has_entry(mac)
                )  # refuses unreadable files first
                record.setdefault("created_config", not antigravity_config(mac).exists())
            installer.place(HERE / app, target, in_place=app == "antigravity")
            state[app] = {**record, "target": str(target)}
            save_state(mac, state)  # before registering: a half-done app can still be uninstalled
            notes = installer.register(app, target, program=apps[app][0], home=mac.home, offer=False)
            if app == "codex":
                state[app]["codex_hooks_untrusted"] = bool(notes.get("codex_hooks_untrusted"))
            state[app].update({k: v for k, v in notes.items() if k != "codex_hooks_untrusted"})
            save_state(mac, state)
            done.append(app)
        except SystemExit as exc:
            failed.append(f"{NAMES[app]}: {exc}")
        except Exception as exc:  # a bad file in one app skips that app only
            failed.append(f"{NAMES[app]}: {type(exc).__name__} while setting it up")
    left: list[str] = []
    if done:
        try:
            left = cleanup(mac, done, ask)
        except (Exception, SystemExit) as exc:
            failed.append(f"Removing the earlier setup stopped ({type(exc).__name__})")
    connection = "not checked"
    if done:
        bins = bin_dir(done[0], destination(mac, done[0]))
        try:
            if not has_key(bins):
                print("\nLogging in: your browser opens; sign in to AuraTeam and approve this Mac.", flush=True)
                login(bins)
            connection = whoami(bins)
        except (Exception, SystemExit) as exc:
            connection = f"FAILED: the check could not run ({type(exc).__name__})"
        if "antigravity" in done:
            try:
                antigravity_check(bin_dir("antigravity", destination(mac, "antigravity")))
            except (Exception, SystemExit) as exc:
                failed.append(f"The Antigravity check could not run ({type(exc).__name__})")
    report(mac, done, failed, left, connection)
    return 1 if failed or connection.startswith("FAILED") else 0


def report(mac: Mac, done: list[str], failed: list[str], left: list[str], connection: str) -> None:
    print("\n── Result ──")
    print("Set up: " + (", ".join(NAMES[a] for a in done) or "nothing"))
    for line in failed:
        print(f"NOT set up: {line}")
    print(f"Connection to AuraTeam: {connection}")
    needs: list[str] = []
    if "codex" in done and (load_state(mac).get("codex") or {}).get("codex_hooks_untrusted"):
        needs.append("Codex: open it, run /hooks and trust the AuraTeam hooks (the installer could not).")
    open_now = running_apps(mac, done) if done else []
    if open_now:
        needs.append(f"Restart {', '.join(NAMES[a] for a in open_now)}: running now, still on what it started with.")
    needs.extend(f"Earlier setup still there: {label}" for label in left)
    if connection == "no key yet":
        needs.append("Log in: run this installer again, or `aurateam login` (with a Studio key: `login --paste`).")
    print("\nLeft for you:" if needs else "\nNothing is left for you to do.")
    for line in needs:
        print(f"  - {line}")
    if done:
        cli = bin_dir(done[0], destination(mac, done[0])) / "aurateam"
        print('\nTo connect a project folder: ask the agent "aurateam init" there (one confirmation), or run')
        print(f'      cd <folder> && {PYTHON} -I "{cli}" init')


def uninstall(mac: Mac, dry_run: bool) -> int:
    state = load_state(mac)
    if not state:
        print("Nothing recorded as installed by this installer: nothing to remove.")
        return 0
    apps = find_apps(mac)
    for app in running_apps(mac, [a for a in state if a in NAMES]):
        print(f"Note: {NAMES[app]} is running: close it, or restart it afterwards.")
    failed = False
    for app in list(state):
        record, target = state[app], destination(mac, app)
        print(f"{'Would remove' if dry_run else 'Removing'} the plugin from {NAMES.get(app, app)} ({target})")
        if dry_run or app not in NAMES:
            continue
        try:
            program = apps[app][0]
            if app in ("claude-code", "codex"):
                if not program:
                    raise SystemExit("its program is not found, so it cannot be unregistered")
                verb = "uninstall" if app == "claude-code" else "remove"
                try:
                    installer.run(program, "plugin", verb, "aurateam@aurateam", check=False)
                    installer.run(program, "plugin", "marketplace", "remove", "aurateam", check=False)
                except (OSError, subprocess.SubprocessError):
                    if not record.get("claude_settings_fallback"):
                        raise
                if record.get("claude_settings_fallback"):
                    installer.remove_from_claude_settings(mac.home, target)
                if app == "claude-code" and record.get("claude_watcher_hook"):
                    installer.remove_watcher_hook(mac.home)
            elif app == "opencode":
                entry = opencode_entry(mac)
                if entry.is_file() and entry.read_text() == installer.opencode_entry_text(target):
                    entry.unlink()
            elif record.get("added_config_entry") and antigravity_has_entry(mac):
                config = antigravity_config(mac)
                data = installer.read_json(config)
                installer.backup(config)
                del data["plugins"]["aurateam"]
                installer.write_data(config, data)
                if record.get("created_config") and data == {"plugins": {}}:
                    config.unlink()
            installer.remove_placed(target)
            del state[app]
            save_state(mac, state)
        except (Exception, SystemExit) as exc:
            print(f"  could not finish: {exc}", file=sys.stderr)
            failed = True
    if not dry_run:
        print(
            "\nKept: your Keychain keys, trusted and connected folders, workspace plugins you added to projects, and "
            "backups under ~/.aurateam. The earlier hand setup is not put back."
        )
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="install.sh", description="Set up the AuraTeam plugin in your coding apps")
    parser.add_argument("--dry-run", action="store_true", help="show the plan; change nothing")
    parser.add_argument("--uninstall", action="store_true", help="remove what this installer added")
    args = parser.parse_args(argv)
    mac = Mac()
    try:
        if args.uninstall:
            return uninstall(mac, args.dry_run)
        if args.dry_run:
            plan(mac)
            return 0
        return install(mac, installer.ask_person)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
