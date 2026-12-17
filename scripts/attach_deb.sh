#!/bin/bash
# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
# Attach the Linux package to a published release.
#
#   scripts/attach_deb.sh [TAG]        (default: v<VERSION>)
#
# The package is built on GitHub's Ubuntu runner, by .github/workflows/linux-package.yml, from
# the release's own tag, and put in place of one already there. This starts that, waits for it,
# and checks that the release then carries the package. scripts/release.sh runs it once the Mac
# app is out; run it by hand to try again after it failed. (agent-farm and agent-frolic have
# one of the same name.)
set -euo pipefail
cd "$(dirname "$0")/.."

REPO=${GITHUB_REPO:-djp3/agent-grange-viz}
TAG=${1:-v$(tr -d '[:space:]' < VERSION)}
DEB="agent-grange-viz_${TAG#v}_amd64.deb"
WORKFLOW=linux-package.yml

die() { echo "attach_deb: $*" >&2; exit 1; }
assets() { gh release view "$TAG" --repo "$REPO" --json assets --jq '.assets[].name'; }
runs() {
    gh run list --repo "$REPO" --workflow "$WORKFLOW" --branch "$TAG" --event workflow_dispatch \
        --limit 20 --json databaseId --jq '.[].databaseId'
}

assets >/dev/null || die "no release $TAG on $REPO"
BEFORE=$(runs)
SAID=$(gh workflow run "$WORKFLOW" --repo "$REPO" --ref "$TAG" 2>&1) \
    || die "could not start the Linux package's build on $TAG: $SAID"
# gh says the new run's address when GitHub returns it. When it does not, the run is the one on
# this tag that was not there a moment ago: GitHub lists a run within seconds of its start.
# (No reader below stops at its first match: under pipefail the writer it left would fail the
# pipeline, and the script would end with nothing said. awk's !n++ reads to the end and keeps
# the first.)
RUN=$(printf '%s\n' "$SAID" | sed -n 's#.*/actions/runs/\([0-9][0-9]*\).*#\1#p' | awk '!n++')
for _ in $(seq 30); do
    [ -n "$RUN" ] && break
    RUN=$(runs | grep -vxF -f <(printf '%s\n' "$BEFORE") | awk '!n++' || true)
    [ -n "$RUN" ] || sleep "${ATTACH_PAUSE:-2}"
done
[ -n "$RUN" ] || die "the Linux package's build was started on $TAG, but its run did not appear; see https://github.com/$REPO/actions/workflows/$WORKFLOW"
URL="https://github.com/$REPO/actions/runs/$RUN"
echo "building $DEB on GitHub: $URL"
gh run watch "$RUN" --repo "$REPO" --exit-status --interval 15 >/dev/null \
    || die "the Linux package's build failed: $URL"
[ -n "$(assets | grep -xF "$DEB" || true)" ] || die "the build finished, but $TAG does not carry $DEB: $URL"
echo "attached: https://github.com/$REPO/releases/download/$TAG/$DEB"
