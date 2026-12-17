# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the two builds (scripts/build_app.sh, scripts/build_deb.sh) share and what keeps them
apart: one Python, one lock of packages, and a workflow each that runs them."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def locked(name: str) -> dict[str, str]:
    """The packages a lock names, each with its version."""
    return dict(re.findall(r"^([a-z0-9._-]+)==([^\s\\]+)", (ROOT / name).read_text(), re.MULTILINE | re.IGNORECASE))


def build_python() -> str:
    return re.search(r"^BUILD_PYTHON=(\S+)$", (ROOT / "scripts" / "check_python.sh").read_text(), re.MULTILINE)[1]


# ---- the packages ------------------------------------------------------------------------

def test_every_package_in_the_lock_has_its_hashes():
    text = (ROOT / "requirements.lock").read_text()
    entries = re.split(r"(?m)^(?=[a-z0-9._-]+==)", text, flags=re.IGNORECASE)[1:]
    assert entries and all("--hash=sha256:" in entry for entry in entries)


def test_every_pin_is_in_the_lock_at_that_version():
    for pins in ("requirements.txt", "requirements-build.txt"):
        named = dict(re.findall(r"^([A-Za-z0-9._-]+)==(\S+)", (ROOT / pins).read_text(), re.MULTILINE))
        assert named and named.items() <= locked("requirements.lock").items(), pins


# ---- the Python --------------------------------------------------------------------------

@pytest.mark.parametrize("version, passes", [("3.14", True), ("3.12", False), ("3.15", False)])
def test_a_build_stops_on_any_python_but_the_one(tmp_path, version, passes):
    assert build_python() == "3.14"
    python = tmp_path / "python3"
    python.write_text(f"#!/bin/sh\necho {version}\n")
    python.chmod(0o755)
    done = subprocess.run([str(ROOT / "scripts" / "check_python.sh"), str(python)], capture_output=True, text=True,
                          timeout=30)
    assert (done.returncode == 0) is passes
    assert passes or (f"is {version}" in done.stderr and "python3.14 -m venv" in done.stderr)


def test_both_builds_look_at_the_python_before_they_use_it():
    for build in ("build_app.sh", "build_deb.sh"):
        text = (ROOT / "scripts" / build).read_text()
        assert text.index('scripts/check_python.sh "$PY"') < text.index("PyInstaller --noconfirm"), build


def test_a_build_that_reuses_the_python_core_needs_no_python_to_build_it_with():
    """SKIP_PYTHON=1, after a change to the window alone: the .venv may be gone, or another's."""
    text = (ROOT / "scripts" / "build_app.sh").read_text()
    reuse, build = text[text.index('if [ "${SKIP_PYTHON:-0}" = 1 ]'):].split("\nelse\n", 1)
    assert "check_python" not in reuse and "check_python" in build[:build.index("\nfi\n")]
    assert "check_python" not in text[:text.index('if [ "${SKIP_PYTHON:-0}" = 1 ]')]


# ---- the workflows -----------------------------------------------------------------------

WORKFLOWS = ROOT / ".github" / "workflows"


def workflow(name: str) -> str:
    """Without its comments."""
    return "\n".join(line for line in (WORKFLOWS / name).read_text().splitlines() if not line.lstrip().startswith("#"))


def test_every_pull_request_is_tested_and_built_on_both_systems_and_sees_no_secret():
    mac, linux = workflow("macos-ci.yml"), workflow("linux-ci.yml")
    for ci in (mac, linux):
        assert "pull_request:" in ci and "pull_request_target" not in ci
        assert "branches: [main, develop]" in ci and "permissions:\n  contents: read" in ci
        assert ".venv/bin/python -m pytest -q" in ci and "secrets." not in ci
    assert "runs-on: macos-latest" in mac and "scripts/build_app.sh" in mac and 'CODESIGN_IDENTITY: "-"' in mac
    assert "runs-on: ubuntu-24.04" in linux and "scripts/build_deb.sh" in linux


def test_every_workflow_uses_the_builds_python_the_lock_and_actions_pinned_to_a_commit():
    found = sorted(path.name for path in WORKFLOWS.glob("*.yml"))
    assert found == ["linux-ci.yml", "linux-package.yml", "macos-ci.yml"]
    for name in found:
        text = workflow(name)
        assert re.findall(r'python-version: "([^"]+)"', text) == [build_python()], name      # in one job of each
        locks = re.search(r"pip install --require-hashes (.*)", text)[1]
        assert locks.split() == ["-r", "requirements.lock"], name
        uses = re.findall(r"uses: (\S+)", text)
        assert uses and all(re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", one) for one in uses), name


def test_the_releases_linux_package_is_built_from_its_tag_with_no_key_of_ours():
    """The keys that sign the Mac app are in a Mac's keychain, and stay there."""
    text = workflow("linux-package.yml")
    assert '[ "$GITHUB_REF_TYPE" = tag ]' in text and '[ "v$VERSION" = "$GITHUB_REF_NAME" ]' in text
    assert "secrets." not in text and "on:\n  workflow_dispatch:" in text and "pull_request" not in text


def test_what_can_change_a_release_is_never_where_other_peoples_code_runs():
    """One step built the package and attached it, with the token for the second in the reach of
    PyInstaller and every package in the app. A step of its own would not do: one can leave
    something behind for the next on the same machine. A job has a machine of its own."""
    build, attach = re.split(r"(?m)^  (?:build|attach):$", workflow("linux-package.yml"))[1:]
    assert re.search(r"(?m)^permissions:\n  contents: read$", workflow("linux-package.yml"))
    assert "permissions:" not in build and "token" not in build.lower() and "persist-credentials: false" in build
    assert "scripts/build_deb.sh" in build and "pip install" in build
    assert "permissions:\n      contents: write" in attach and "needs: build" in attach and "github.token" in attach
    assert not re.search(r"checkout|setup-python|scripts/|python|pip ", attach)


GH = r"""#!/bin/bash
echo "gh $*" >> "$CALLS"
case "$1 $2" in
    "release view") cat "$ASSETS" 2>/dev/null; [ -f "$ASSETS" ] ;;
    "run list") echo 7; ! grep -q '^gh workflow run' "$CALLS" || echo 8 ;;
    "workflow run") [ -z "${SAYS_WHERE:-}" ] || echo "https://github.com/djp3/agent-grange-viz/actions/runs/9" ;;
    "run watch") [ -z "${BREAKS:-}" ] || exit 1; echo "${LEAVES:-agent-grange-viz_9.9.9_amd64.deb}" >> "$ASSETS" ;;
esac
"""


@pytest.mark.parametrize("how, code, says, watched", [
    ({}, 0, "attached: https://github.com/djp3/agent-grange-viz/releases/download/v9.9.9/agent-grange-viz_9.9.9_amd64.deb", "8"),
    ({"SAYS_WHERE": "1"}, 0, "actions/runs/9", "9"),
    ({"BREAKS": "1"}, 1, "the Linux package's build failed: https://github.com/djp3/agent-grange-viz/actions/runs/8", "8"),
    ({"LEAVES": "another.deb"}, 1, "v9.9.9 does not carry agent-grange-viz_9.9.9_amd64.deb", "8"),
    ({"ASSETS": "/nowhere"}, 1, "no release v9.9.9", None),
])
def test_the_package_is_attached_by_the_run_that_was_started_or_it_is_said_why_not(tmp_path, how, code, says, watched):
    """Run for real, with GitHub stood in for. Run 7 is an earlier one on the same tag."""
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(GH)
    gh.chmod(0o755)
    (tmp_path / "calls").touch()
    (tmp_path / "assets").write_text("agent-grange-viz-9.9.9.zip\nappcast.xml\n")
    env = {"PATH": f"{gh.parent}:/usr/bin:/bin", "CALLS": str(tmp_path / "calls"), "ASSETS": str(tmp_path / "assets"),
           "ATTACH_PAUSE": "0", **how}
    done = subprocess.run([str(ROOT / "scripts" / "attach_deb.sh"), "v9.9.9"], capture_output=True, text=True, env=env,
                          timeout=60)
    assert done.returncode == code and says in done.stdout + done.stderr, done.stdout + done.stderr
    calls = (tmp_path / "calls").read_text()
    assert watched is None or f"gh run watch {watched} " in calls
    assert (watched is not None) == ("gh workflow run linux-package.yml --repo djp3/agent-grange-viz --ref v9.9.9" in calls)
