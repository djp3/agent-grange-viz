#!/bin/bash
# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the Linux package, dist/agent-grange-viz_<VERSION>_amd64.deb, for Ubuntu 24.04 and what
# is made from it (Linux Mint 22), and Debian 13. The counterpart of build_app.sh, around the
# same Python core.
#   scripts/build_deb.sh                    # AGENT_GRANGE_VIZ_DIST_DIR=<folder> puts it elsewhere
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
PY=${PYTHON:-./.venv/bin/python3}

fail() { printf 'build_deb: %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || fail "Linux is required"
command -v dpkg-deb >/dev/null || fail "dpkg-deb is required"
# amd64 is what is released. Another, arm64 say, can be built to try it on such a machine.
arch=$(dpkg --print-architecture)
[ "$arch" = amd64 ] || [ "${ANY_ARCH:-0}" = 1 ] || fail "amd64 is required (ANY_ARCH=1 builds for this machine's $arch)"
scripts/check_python.sh "$PY"

version=$(tr -d '\r\n' < VERSION)
[[ "$version" =~ ^[0-9]+(\.[0-9]+){1,3}([.+~-][A-Za-z0-9.+~:-]+)?$ ]] || fail "VERSION is not a Debian-compatible version: $version"
dist_dir=${AGENT_GRANGE_VIZ_DIST_DIR:-$ROOT/dist}
mkdir -p "$dist_dir"
deb="$dist_dir/agent-grange-viz_${version}_$arch.deb"
work=$(mktemp -d "${TMPDIR:-/tmp}/agent-grange-viz-deb.XXXXXX")
trap 'rm -rf "$work"' EXIT

step() { printf '\n==> %s\n' "$*"; }
step "Build the Python core"
"$PY" -m PyInstaller --noconfirm --clean --log-level WARN \
    --distpath "$work/dist" --workpath "$work/work" packaging/agent-grange-viz-core.spec
core="$work/dist/agent-grange-viz-core/agent-grange-viz-core"
[ -x "$core" ] || fail "PyInstaller did not create the core executable"
AGENT_GRANGE_VIZ_VERSION="$version" "$core" --selfcheck || fail "the packaged core failed its self-check"

step "Stage Debian package"
stage="$work/root"
app="$stage/usr/lib/agent-grange-viz"
doc="$stage/usr/share/doc/agent-grange-viz"
# 512x512 is the largest size the icon theme of Ubuntu 24.04 has a folder for: in one of
# 1024x1024 the icon would not be looked for. The picture may be larger than its folder says.
icons="$stage/usr/share/icons/hicolor/512x512/apps"
install -d "$stage/DEBIAN" "$app" "$doc" "$icons" "$stage/usr/bin" "$stage/usr/share/applications"
cp -a "$work/dist/agent-grange-viz-core" "$app/"
install -m 755 linux/host.py "$app/host.py"
install -m 644 VERSION "$app/VERSION"
install -m 755 linux/agent-grange-viz "$stage/usr/bin/agent-grange-viz"
install -m 644 linux/net.djp3.agent-grange-viz.desktop "$stage/usr/share/applications/net.djp3.agent-grange-viz.desktop"
install -m 644 resources/icon.png "$icons/agent-grange-viz.png"
install -m 644 LICENSE "$doc/copyright"
install -m 644 NOTICE "$doc/NOTICE"
sed -e "s/@VERSION@/$version/g" -e "s/^Architecture: .*/Architecture: $arch/" packaging/debian/control > "$stage/DEBIAN/control"

step "Build and verify Debian package"
dpkg-deb --build --root-owner-group "$stage" "$deb" >/dev/null
dpkg-deb --info "$deb" >/dev/null
dpkg-deb --contents "$deb" >/dev/null
printf 'Built %s\n' "$deb"
