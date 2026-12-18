# Linux Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Linux terminal and packaged desktop support, distributing an integrated GTK/VTE viewer as a Debian/Ubuntu `.deb` while keeping the Python viewer and macOS product behavior intact.

**Architecture:** Keep `main.py` and the Textual viewer as the shared UI/core. Add a GTK4/VTE host that launches a Linux-built PyInstaller core inside a PTY; package the host, core, desktop entry, and icon in a `.deb`, and use XDG paths for packaged settings/logs.

**Tech Stack:** Python 3, Textual/Rich, PyInstaller, GTK4, PyGObject, VTE, Debian packaging, pytest, Linux CI.

**Spec:** `docs/superpowers/specs/2026-12-04-linux-support-design.md`

## Global Constraints

- Keep Python/Textual as the shared viewer implementation; do not build a second viewer UI.
- Build the Linux core on Linux; never reuse a macOS-built frozen binary.
- Use `$XDG_CONFIG_HOME` (falling back to `~/.config`) for packaged settings and `$XDG_STATE_HOME` (falling back to `~/.local/state`) for packaged logs.
- Continue honoring `AGENT_GRANGE_VIZ_SETTINGS`; preserve source-checkout paths and macOS paths.
- Linux distribution is a `.deb` updated via APT; no custom in-app updater, Flatpak, AppImage, or RPM in scope.
- Keep macOS signing, notarization, appcast, Sparkle, and release steps unchanged and separate.
- Preserve the viewer's current read-only behavior apart from its existing peer-ping request; do not add Docker access, observed-data persistence, or new data sources.

## Review Focus

- Missing, empty, or relative XDG variables must select deterministic user config/state paths; test fallback and relative-value behavior in Task 1.
- `AGENT_GRANGE_VIZ_SETTINGS` must take precedence over the Linux default; test in Task 1.
- A missing or non-executable packaged core must produce a visible actionable shell error; test in Task 2.
- Child exit and restart must not leave duplicate PTY processes or close the desktop window without a useful state; test lifecycle in Task 2.
- Existing checkout and macOS path behavior must remain unchanged; retain and run those assertions in Task 1.

---

### Task 1: Platform-aware settings and log paths

**Files:**
- Modify: `apppaths.py`
- Modify: `tests/test_apppaths.py`

**Interfaces:**
- Produces: `data_dir() -> Path` and `log_dir() -> Path` continue to provide the paths consumed by settings and logging; no public call signature changes.

- [ ] **Step 1: Add failing path tests**

Add tests for frozen Linux mode with `XDG_CONFIG_HOME` and `XDG_STATE_HOME` set, with both unset (home-directory fallbacks), and with empty/relative values (fallback rather than using invalid relative paths). Add a test that `AGENT_GRANGE_VIZ_SETTINGS` continues to override the computed default in `settings.py`, using the existing settings test fixture/pattern. Keep the existing checkout and Mac path tests unchanged.

- [ ] **Step 2: Run focused tests and verify failure**

Run: `python -m pytest tests/test_apppaths.py tests/test_settings.py -q`
Expected: new Linux path tests fail because frozen paths currently always use `~/Library`.

- [ ] **Step 3: Implement platform-aware path selection**

Update `apppaths.py` so frozen Linux mode uses valid absolute XDG environment paths or the specified home fallbacks; frozen macOS mode keeps its current Library paths and source mode remains beside the code. Keep `log_file()` derived from `log_dir()`.

- [ ] **Step 4: Run focused tests**

Run: `python -m pytest tests/test_apppaths.py tests/test_settings.py -q`
Expected: all path and settings tests pass, including the unchanged checkout and macOS assertions.

---

### Task 2: GTK/VTE desktop host

**Files:**
- Create: `linux/agent_grange_viz_linux.py`
- Create: `tests/test_linux_shell.py`

**Interfaces:**
- Consumes: the packaged core executable path and existing `main.py` CLI (`--demo`).
- Produces: a GTK4 window embedding a VTE terminal that starts the core process, exposes demo/restart/font/copy/paste/quit actions, mirrors terminal titles, and reports startup/exit errors.

- [ ] **Step 1: Add failing host behavior tests**

Test the shell's core-path validation, demo argument selection, child-exit state, and restart behavior using a fake process/session adapter so tests do not require a graphical display. Test that an invalid core path yields an actionable error state and that restarting after exit starts one process, not multiple processes.

- [ ] **Step 2: Run focused tests and verify failure**

Run: `python -m pytest tests/test_linux_shell.py -q`
Expected: FAIL because the Linux host module and session behavior do not exist.

- [ ] **Step 3: Implement the GTK4/VTE host**

Add a Python GTK4 host that embeds VTE, launches the bundled core through VTE's PTY process API, supports `--demo`, handles restart and graceful quit, maps title changes to the window title, and implements the selected native actions. On process start failure or non-zero exit, keep the window open and show a useful error with a restart action.

- [ ] **Step 4: Run focused tests**

Run: `python -m pytest tests/test_linux_shell.py -q`
Expected: PASS without requiring a display server.

- [ ] **Step 5: Run an interactive Linux smoke test**

Run the host under a Linux desktop session with the built core; verify live launch, demo launch, title update, font sizing, copy/paste, restart, and graceful quit.
Expected: each action works in the integrated window and child processes are reaped.

---

### Task 3: Debian package and desktop integration

**Files:**
- Create: `debian/control`
- Create: `debian/rules`
- Create: `debian/install`
- Create: `debian/agent-grange-viz.desktop`
- Create or reuse: Linux build script and package icon under `scripts/` and `packaging/`
- Test: `tests/test_linux_package.py`

**Interfaces:**
- Consumes: Task 1 Linux paths and Task 2 host; PyInstaller core spec at `packaging/agent-grange-viz-core.spec`.
- Produces: a `.deb` that installs the host, Linux-built onedir core, desktop entry, icon, and GTK/VTE runtime dependencies; package installation and updates are handled by APT.

- [ ] **Step 1: Add failing package-layout tests**

Test the package metadata and build output for the expected executable, core directory, desktop entry, icon, and declared GTK/VTE dependencies. Assert that Linux build commands do not call the macOS `build_app.sh`, signing, or notarization scripts.

- [ ] **Step 2: Run focused tests and verify failure**

Run: `python -m pytest tests/test_linux_package.py -q`
Expected: FAIL because Linux package metadata and build target do not exist.

- [ ] **Step 3: Add Linux build/package definitions**

Configure a Linux-native PyInstaller onedir build and Debian package rules. Install the GTK/VTE host and its Python GI/GTK/VTE runtime dependencies from Debian packages; install the core under `/usr/lib/agent-grange-viz/`, and register the desktop entry and icon. Ensure the launcher passes the installed core location and version to the host.

- [ ] **Step 4: Build and inspect the package**

Run: `dpkg-buildpackage -us -uc -b`
Expected: successful `.deb` creation; inspect with `dpkg-deb --contents` and `dpkg-deb --field` to verify files and runtime dependencies.

- [ ] **Step 5: Install and launch in a clean Debian/Ubuntu environment**

Install the generated package in a clean supported environment, launch the desktop entry in demo mode, and verify settings/log directories are created under XDG defaults. Remove and reinstall the package to verify installation is repeatable.
Expected: package installs, launches, and uninstalls cleanly without modifying the macOS bundle or release artifacts.

---

### Task 4: Linux CI and contributor documentation

**Files:**
- Create: `.github/workflows/linux.yml`
- Modify: `DEVELOPMENT.md`
- Modify: `README.md`

**Interfaces:**
- Consumes: Linux test and build commands from Tasks 1–3.
- Produces: reproducible Linux test/package validation and documented Linux run/install steps without changing macOS instructions.

- [ ] **Step 1: Add Linux CI workflow**

Run the existing pytest suite and Linux path/shell/package tests on Ubuntu. Install the GTK/VTE and Debian packaging dependencies needed for validation, build the `.deb`, and run a package install/launch smoke test in demo mode. Keep existing macOS release workflows/scripts untouched.

- [ ] **Step 2: Document source and packaged usage**

Document Python source-mode setup/run, the Debian/Ubuntu `.deb` installation route, APT updates, XDG storage locations, and the Linux desktop dependencies. Keep macOS install/build/release instructions as a separate platform path.

- [ ] **Step 3: Run full Linux verification**

Run: `python -m pytest -q` and the CI-equivalent package build/install smoke test.
Expected: all tests pass, `.deb` installs and launches in demo mode, and the existing macOS-oriented tests remain passing on their supported runner.
