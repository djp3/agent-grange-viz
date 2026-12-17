# Linux Support Design

## Goal

Add a Linux experience that follows the current macOS product: the existing Python/Textual viewer runs on Linux, and users can install and launch it as a desktop application. The first distribution target is Debian/Ubuntu with `.deb` packaging and package-manager updates.

## Existing behavior and constraints

The Python viewer (`main.py`, `live.py`, `model.py`, and related modules) owns the monitoring UI and communicates with the local grange API. Its runtime dependency is Textual; network access uses the Python standard library. The viewer already has demo mode and terminal-oriented interaction. The macOS application is a separate Swift/AppKit host that embeds a terminal using SwiftTerm and uses Sparkle for updates. The macOS build and release scripts depend on Apple tooling and must remain macOS-specific.

The Linux implementation must preserve the viewer's live and demo behavior and must not add Docker access, persist observed grange data, or alter the macOS release path.

## Architecture

Keep the Python/Textual viewer as the shared product implementation. Add a GTK/VTE desktop host on Linux. The host starts the viewer as a child process connected through a PTY, embeds its terminal, mirrors terminal title changes, and owns the desktop window lifecycle. This gives Linux users an integrated desktop app without duplicating viewer screens, diagnosis logic, or keybindings.

The Linux shell should provide the applicable macOS-shell controls: restart, demo mode, font sizing, copy/paste, graceful quit, and useful startup/exit error handling. The shell should not reimplement viewer behavior. The macOS Swift/AppKit shell continues to use its existing implementation independently.

## Linux runtime and filesystem behavior

The viewer must run from source in a Linux terminal with Python and the project's declared dependencies. The desktop package builds its Python core on Linux; a macOS-built frozen binary must never be reused. The GTK/VTE host and its native runtime dependencies are provided by the Debian/Ubuntu package system.

In packaged Linux mode, settings use `$XDG_CONFIG_HOME` (falling back to `~/.config`) and logs use `$XDG_STATE_HOME` (falling back to `~/.local/state`). Continue honoring `AGENT_GRANGE_VIZ_SETTINGS`. Preserve current source-checkout behavior and macOS locations.

## Packaging and updates

Produce a Linux `.deb` containing the GTK/VTE host, Linux-built Python core, desktop entry, and icon. Declare GTK/VTE runtime dependencies in package metadata. Users install and update through APT or a compatible Debian package manager; Linux does not receive a custom in-app updater. Keep macOS signing, notarization, appcast, and Sparkle release steps unchanged and separate.

## Testing and acceptance

- Run the existing Python test suite on Linux and preserve the macOS test/build path.
- Add tests for Linux XDG settings/log path selection and the settings environment override.
- Add a Linux CI/package smoke test that builds the `.deb`, installs it in a clean Debian/Ubuntu environment, and launches the viewer in demo mode.
- Verify the desktop host can start the core, mirror its title, handle restart/quit, and display a useful error if the child process cannot start.
- Verify source-mode paths and existing macOS paths remain unchanged.
- Verify the Linux viewer continues to observe the local grange API only and retains its current read-only behavior apart from the existing ping request.

## Out of scope

- Porting AppKit, Sparkle, or the macOS release pipeline to Linux.
- A custom Linux updater, Flatpak, AppImage, RPM, or non-Debian package formats.
- Replacing the Textual viewer with a second UI implementation.
- Adding new grange data sources or persistent monitoring history.
