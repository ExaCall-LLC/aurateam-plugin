#!/bin/bash
# AuraTeam plugin for coding apps: the macOS installer for version 0.4.0.
#
#   bash install.sh              set up every supported app found on this Mac (run again to update or repair)
#   bash install.sh --dry-run    show what it would do; changes nothing
#   bash install.sh --uninstall  remove what this installer added
#
# It fetches exactly this version of the release and checks it against the fingerprint below before running any of it,
# so the SHA-256 of this one file (published in the README) pins everything. Needs macOS, no sudo.
set -euo pipefail

VERSION="0.4.0"
RELEASE_SHA256="d11eecc406a9ef007fbf7ed824b6acf2eea136802e1b76115af725c87edbbd62"
REPOSITORY="https://github.com/ExaCall-LLC/aurateam-plugin"
PYTHON=/usr/bin/python3

fail() { echo "AuraTeam installer: $*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || fail "this installer is for macOS."
[ "$(id -u)" != "0" ] || fail "run it as yourself, without sudo."
"$PYTHON" -I -c 'pass' >/dev/null 2>&1 || fail "python3 is missing: run 'xcode-select --install', then try again."

here=$(cd "$(dirname "$0")" && pwd)
work=""
cleanup() { if [ -n "$work" ]; then rm -rf "$work"; fi; }
trap cleanup EXIT

if [ -f "$here/macos.py" ] && [ -f "$here/install.py" ] && [ -f "$here/VERSION" ]; then
  release="$here" # run from a copy of the release
else
  work=$(mktemp -d)
  echo "Fetching AuraTeam plugin ${VERSION}…"
  /usr/bin/curl -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 20 --max-time 300 -o "$work/release.tar.gz" \
    "$REPOSITORY/archive/refs/tags/v$VERSION.tar.gz" || fail "could not download version $VERSION."
  mkdir "$work/release"
  /usr/bin/tar -xzf "$work/release.tar.gz" -C "$work/release" --strip-components 1
  release="$work/release"
fi

# The same fingerprint release.py computes: every file of the release but this script and the README.
"$PYTHON" -I - "$release" "$RELEASE_SHA256" <<'PY' || fail "the release does not match this installer: nothing was run."
import hashlib, os, sys
root, wanted = sys.argv[1], sys.argv[2]
lines = []
for folder, folders, files in os.walk(root):
    folders[:] = [f for f in folders if not (folder == root and f == ".git")]
    for name in files + [f for f in folders if os.path.islink(os.path.join(folder, f))]:
        path = os.path.join(folder, name)
        relative = os.path.relpath(path, root)
        if relative in ("install.sh", "README.md"):
            continue
        if os.path.islink(path):
            sys.exit(1)
        with open(path, "rb") as handle:
            lines.append(hashlib.sha256(handle.read()).hexdigest() + "  " + relative + "\n")
sys.exit(0 if hashlib.sha256("".join(sorted(lines)).encode()).hexdigest() == wanted else 1)
PY

status=0
"$PYTHON" -I "$release/macos.py" "$@" || status=$?
exit "$status"
