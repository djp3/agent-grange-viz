# Developing agent-grange-viz

The viewer is a Python [Textual](https://textual.textualize.io) program. The Mac and Linux apps
are thin native shells around it: a window with a terminal in it that runs a PyInstaller build of
the Python code. On the Mac that is [SwiftTerm](https://github.com/migueldeicaza/SwiftTerm), with
[Sparkle](https://sparkle-project.org) for updates; on Linux GTK 4 and VTE. Everything the viewer
does happens in Python, so day-to-day development touches neither. Beyond Textual, which draws,
the [cryptography](https://cryptography.io) library, which opens the key the viewer signs
with and signs with it (`signkey.py`), and [pyOpenSSL](https://www.pyopenssl.org), which makes
the encrypted connection to a grange over the OpenSSL inside that library (`grange_tls.py`), it
uses only Python's standard library.

## Layout

| path | what |
|------|------|
| `main.py` | the Textual app: the window, its keys, the top line, the terminal's title, the command line, the log |
| `model.py` | the contract between sources and views: a `Snapshot` of this Mac's grange, its sidecar, every peer and every lead agent of one group. `None` means "not known", and every time is a number of seconds: an age, or how long is left |
| `stack.py` | the Stack: where each column breaks, what it says about it, the grid, the diagnosis and every tooltip, as functions of a `Snapshot` |
| `panels.py` | the liveness and tailnet panels above the grid |
| `agentrow.py` | the agents' strip under the grid: a cell for every lead agent, with how many agents it lists and what state they are in, and its tooltips |
| `news.py` | the lead agents under the diagnosis: how each one's statement stands and what the statements said, drawn from a `Snapshot` |
| `raw.py` | the raw gossip pane beside them: one lead agent's gossip message as JSON, and whom to ask about |
| `board.py` | how a source works out what the statements said: one whole board from `GET /v1/agents` compared with the next |
| `hints.py` | the bar at the foot of the window: the keys, drawn as agent-farm's footer and agent-frolic's hints are, fitted to the window's width |
| `live.py` | the live source: reads the grange on threads of its own, the sidecar through it, and works every age out as of now |
| `grange_tls.py` | the encrypted connection to a grange (TLS 1.3, the X25519MLKEM768 key exchange, a grange's own ML-DSA-44 key), and holding the grange to the key whose hash, its fingerprint, a person confirmed. The same module as agent-farm's and agent-frolic's. It is pyOpenSSL and not Python's `ssl`, which is built on the system's OpenSSL: 3.0 on Ubuntu 24.04, where the Linux package is made, and too old for a grange |
| `grangeapi.py` | the grange's API as agent-grange 1.5.0 serves it, at the address the viewer was given, which is all the viewer reads, each call over an encrypted connection held to the confirmed fingerprint, and signed: `GET /health`, `/version`, `/v1/agents`, `/v1/mesh`, `/v1/mesh/gossip`, `/v1/tailnet`, and `POST /v1/tailnet/ping` |
| `demo.py`, `demosim.py` | the demo source, and the simulation of a made-up team behind it |
| `rows.py` | the parts of the window, which draw again only the rows that changed |
| `theme.py`, `fmt.py` | the colors, and how numbers are written |
| `settings.py` | persisted settings; a new setting is a dataclass field with a default. Which grange is read is one: its address and port, which `AGENT_GRANGE_VIZ_GRANGE` names for one run. The fingerprint confirmed for each grange is another, by address and port |
| `settingsscreen.py` | the settings, which `s` opens over the window: the address and the port are typed there, saved, and read at once; the grange's fingerprint is compared there, confirmed, and forgotten; and the key file the calls are signed with, and its passphrase |
| `address.py` | what is taken for the address and the port of a grange, wherever they come from, and how the two are written |
| `apppaths.py` | where the log and the settings live: next to the code from a checkout, where the platform says in the packaged app |
| `desktop.py`, `mac_desktop.py`, `linux_desktop.py` | what differs from one system to another, behind one interface ([Platforms](#platforms)) |
| `signkey.py` | the key the viewer signs with: opens its file (an ML-DSA-44 private key in PEM, under a passphrase, as agent-grange's `make new-key` writes one), reads the entry file beside it, which says whose key it is, turns away a key that is not a read-only agent's, and makes the six headers that sign a call. It follows agent-farm's `grange_key.py` |
| `signing.py` | what signs the viewer's calls while it runs: the key the settings name, opened with the passphrase the system's store keeps, and what became of opening it |
| `docs/` | `openapi.yaml`, the specification of the grange's routes, the four the viewer reads the mesh and the tailnet from among them; `data-sources.md`, the survey that came before them; `screenshot.png`, for the README |
| `macos/` | the SwiftPM package for the host app (`Package.swift`, `Sources/AgentGrangeViz`, `Info.plist`) |
| `linux/` | Linux's window (`host.py`), its command and its menu entry |
| `resources/` | the icon's drawings and the pictures made from them, for both apps |
| `packaging/` | the PyInstaller spec, which both builds use, and `debian/`, what only the Linux package needs |
| `.github/workflows/` | `macos-ci.yml` and `linux-ci.yml`, on every pull request; `linux-package.yml`, for a release |
| `scripts/` | `build_app.sh`, `build_deb.sh`, `check_python.sh`, `sign_app.sh`, `release.sh`, `attach_deb.sh`, `sparkle_tools.sh`, `check_sparkle_key.sh`, `sparkle_public_key.sh`, `check_appcast.py`, `locked_venv.sh`, `check_min_macos.py`, `render_icon.sh`, `make_icon.sh` |
| `release-notes/` | one file per release, written for people who use the app |
| `tests/` | plain pytest; `standins.py` holds a stand-in grange, and `answers/` what granges answered for the sidecar's routes, with the requirements' examples for the mesh and the gossip message |
| `VERSION` | the single source of the version number |

## Running from source

    python3.14 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements.lock
    .venv/bin/python main.py             # the grange on 127.0.0.1:7788, or where the settings say
    .venv/bin/python main.py --port 17981
    AGENT_GRANGE_VIZ_GRANGE=192.168.1.20:7788 .venv/bin/python main.py   # another grange, for this run
    .venv/bin/python main.py --demo      # a made-up team, every row filled
    .venv/bin/python main.py --demo --at 165 --shot frame.svg --size 150x46   # one frame, headless
    .venv/bin/python -m pytest           # the tests: no network, no real settings

From a checkout the settings file is `settings.json` next to the code (or
`AGENT_GRANGE_VIZ_SETTINGS`), and the log is `logs/agent-grange-viz.log`.

The tests are plain pytest. The ones that drive the window use Textual's `run_test` with a
source that hands out whatever snapshot it was given (`Scripted` in `tests/standins.py`), and
are run by a small decorator, `drive`, so there is no async plugin to install. No test touches
the real settings or reaches the network: `tests/conftest.py` sees to both.

To look at a state the demo does not reach, build a `Snapshot` by hand, as the tests do
(`today`, `healthy` and `not_running` in `tests/standins.py`), and hand it to `main.shoot`.

## Platforms

What differs between the Mac and Linux is behind `desktop.py`, and no other module looks at
`sys.platform` (a test holds every module to that). `Desktop` says what the viewer needs:

- where the packaged app keeps its log and its settings (`app_log_dir`, `app_data_dir`);
- the signals it is to end cleanly on (`quit_signals`);
- what to call the computer on screen: "this Mac";
- where a secret is kept, and under what name it is told to the user (`keep_secret`,
  `read_secret`, `secret_store`): the Keychain on the Mac, through Apple's `security`, and the
  desktop's keyring on Linux, through libsecret's `secret-tool`, which the Linux package
  recommends (`libsecret-tools`) and does not need. A secret goes to either on its
  standard input and never on a command line. No test reaches the real one
  (`no_secret_store` in `tests/conftest.py`).

`mac_desktop.py` and `linux_desktop.py` each provide it, and `current()` picks one. On a system
that has none it raises, and does not take it for one of these. A platform module imports
nothing of the viewer's but `desktop.py`. agent-farm and agent-frolic are built the same way.

The shared tests run as on the Mac wherever they run (`one_platform` in `tests/conftest.py`), so
that the words on screen can be written down in them.

Each system has a window of its own around the same Python core: `macos/` (Swift, SwiftTerm) and
`linux/host.py` (GTK 4, VTE). The window gives the viewer a terminal and its version, shows its
title, and starts it again with or without `--demo`. It ends it with SIGTERM.

It also tells the viewer, through its terminal, what a terminal has no word for: nobody can see
the window (minimized, wholly behind others, on another desktop), and later that it can be seen
again. These are the keys F34 and F35, which no keyboard has, as in agent-farm and agent-frolic. In
between the viewer draws nothing, which is nearly all its work, and reads the grange as ever
(`GrangeViz.see`). A terminal that says nothing of it, iTerm2 say, has a viewer that always draws.
The Mac says outright when a window cannot be seen. GTK 4 often does not, so `linux/host.py` also
goes by whether the window is still painted (`look`); on X11 a desktop may go on painting a window
that is wholly covered, and the viewer then draws as if it were seen.

**Another system**, Windows say, is a sibling of these two:

- a `windows_desktop.py`, named in `current()` and in the PyInstaller spec;
- a window in `windows/`, around the same Python core;
- a build script, and what it needs in `packaging/windows/`;
- a workflow, the twin of the other two, and a step in the release.

Nothing in the shared code is known to need a system like Unix. Nobody has run it on Windows.

## Linux

For Ubuntu 24.04, what is made from it (Linux Mint 22), and Debian 13. The window runs under the
system's own `python3`, which GTK's and VTE's bindings are made for. The viewer inside it is
built with Python 3.14, which Ubuntu 24.04 does not have: it is in the deadsnakes PPA.

    sudo add-apt-repository ppa:deadsnakes/ppa
    sudo apt install python3.14 python3.14-venv libpython3.14 python3-gi gir1.2-gtk-4.0 gir1.2-vte-3.91 \
        hicolor-icon-theme xvfb xauth x11-utils dbus-daemon xdotool mutter  # the last seven for the tests
    python3.14 -m venv .venv
    .venv/bin/pip install --require-hashes -r requirements.lock
    /usr/bin/python3 linux/host.py --demo    # the window, around the viewer from this checkout
    scripts/build_deb.sh                     # -> dist/agent-grange-viz_<version>_amd64.deb

### Trying it on a desktop

The tests open the real window and unpack the real package, but have no desktop around them. A
change to the Linux app is tried on one before it is released. The package of every pull request
is on the page of its **Linux** run, under Artifacts. Install it, and check that:

1. **agent-grange-viz** is in the applications menu with its icon, and the dock shows the same
   icon for the window.
2. The grid is drawn whole: the lines meet, the dots line up, and nothing is a box where a
   character should be. The title has its rooster and its dishes.
3. Hovering a cell brings up its tip, and the wheel scrolls the columns.
4. The menu shows the demo and goes back, restarts the viewer, and sizes the text. After it
   closes, the arrow keys still pick a column.
5. **Open Log Folder** opens the folder in the file manager.
6. `q` closes the window, and so does its close button, and a few seconds later no
   `agent-grange-viz-core` is left running.
7. Chosen from the menu while it is open, it comes forward, and there is still one window.
8. `top` shows `agent-grange-viz-core` using a percent or two of a processor. Some ten seconds
   after the window is minimized, or wholly covered by another, it uses next to none, and the
   window is up to date the moment it is back. Try it on Wayland and on X11.

## Building the Mac app

    scripts/build_app.sh                 # -> dist/agent-grange-viz.app

PyInstaller makes the Python side and `swift build` the window; Sparkle's framework, which
SwiftPM downloads, is copied into the bundle beside them. The result is signed ad-hoc, which
is enough to run it on the Mac that built it. It needs Xcode's command line tools, and Python
3.14 in `.venv`: both builds stop on any other (`scripts/check_python.sh`).

Dependencies are pinned exactly in `requirements.txt` and `requirements-build.txt`, and
`requirements.lock` lists every package, indirect ones included, with the hashes of their
files. `scripts/locked_venv.sh` makes a virtual environment holding exactly that, and a
release is built from one. To upgrade a package, change its pin and regenerate the lock; the
command is at the top of `requirements.txt`.

**The minimum macOS is 27**, declared in `macos/Info.plist` (`LSMinimumSystemVersion`, which
Finder checks before it opens the app) and in `macos/Package.swift`, which the Swift
executable records as its own. It follows the bundled Python: releases are built with
Homebrew's, which Homebrew builds for the macOS it runs on, so nearly every part of the Python
tree records macOS 27 as its minimum. `scripts/check_min_macos.py`, the check agent-farm and
agent-frolic share, holds the whole app to that before it is signed: the build stops when any
Apple-silicon binary inside needs more than `Info.plist` says, or when the app's own
executable records another minimum than it. When the build Mac moves to a newer macOS and
Homebrew's Python follows, it lists the files that need more; then either raise the minimum
in both files and in the README, or build with a Python made for older systems (python.org's
installer). `scripts/build_app.sh` also stops at once on a macOS before 27, and says what
works there.

An app built for macOS 27 gets its window's title at the left of the title bar, beside the
buttons, and macOS has no setting for that. `macos/Sources/AgentGrangeViz/CenteredTitle.swift`,
the same file as in the other two apps, hides the system's title and draws a label in the
middle of the bar in its place; the window keeps its title for the Dock, Mission Control and
VoiceOver.

The window has SwiftTerm draw with Metal, which SwiftTerm calls experimental. When something looks
wrong, see whether it still does with **View ▸ Draw with Metal** off. After an update of SwiftTerm,
look at the window both ways, on a Retina screen and on an ordinary one, and switch **Font
Smoothing** with Metal on: Metal keeps the glyphs it has drawn, so the switch starts it afresh.

The viewer writes that title itself (OSC 0): the rooster, the name, the version, and a radar
dish for each teammate's grange it reaches. The Mac app shows the same words until the viewer
sets its own, and takes its title back whenever the viewer ends.

The icon is drawn in `resources/icon.svg`. `scripts/render_icon.sh` renders it (it
needs `rsvg-convert`), and a build only checks that the rendering is current.

During development `swift run` in `macos/` starts the window alone, and
`AGENT_GRANGE_VIZ_CORE=<an executable>` points it at any viewer to run inside. The assembled
app ignores that variable.

Only a release updates itself. A `swift run` has no `Info.plist`, and `scripts/build_app.sh`
leaves the feed out of a copy unless it is told it is a release (`WITH_UPDATES=1`, which
`scripts/release.sh` sets, for a dry run too), so neither starts Sparkle and **Check for
Updates…** stays greyed out in both. A copy built by hand has the installed copy's bundle
id, and with it that copy's Sparkle preferences: carrying the feed, a build from a branch
would poll the releases and, with automatic installs on, be replaced by the published app as
it quit. How a copy is signed does not decide it: one built by hand with a Developer ID
carries no feed either. agent-farm and agent-frolic do the same.

Sparkle is named in three places, raised together: the minimum in `macos/Package.swift`, the
version that is linked in `macos/Package.resolved`, and the SHA-256 of that release's tools
in `scripts/sparkle_tools.sh`. The build holds SwiftPM to `Package.resolved`
(`--only-use-versions-from-resolved-file`): a minimum raised without the pin stops the build,
where SwiftPM left to itself would move the pin and rewrite the file. To raise Sparkle, run
`swift package update sparkle` in `macos/`, commit the new `Package.resolved`, and add the
new tools' hashes.

## Releasing

`scripts/release.sh` builds the app from the lock, signs it with a Developer ID under the
hardened runtime, has Apple notarize it, staples it, zips it, writes a Sparkle appcast signed
with this app's EdDSA key, tags `v<VERSION>` and publishes the GitHub release with the zip
and `appcast.xml` attached. Then it has GitHub build the Linux package from that tag, and waits
until the release carries it (`scripts/attach_deb.sh`, `linux-package.yml`). If that part fails
the Mac app stays out; try again with `scripts/attach_deb.sh v<VERSION>`. No key of ours is on
GitHub, and the `.deb` is not signed. The notes in `release-notes/<VERSION>.md` go into the appcast,
where Sparkle's update window shows them, and onto the GitHub release.

The key signs twice. The zip's signature sits in the appcast's `<enclosure>`, and the app
checks it before it unpacks an update (`SUVerifyUpdateBeforeExtraction`). The appcast's own
signature is a comment at its end, and covers the rest: which version is on offer, which
macOS it needs, where the zip is, the notes. The app takes no feed without it
(`SURequireSignedFeed`), and Sparkle will not start with that key set and the other missing.
`scripts/check_appcast.py` and Sparkle's `sign_update --verify` hold the release to both
before anything is tagged.

Installed apps poll
`https://github.com/djp3/agent-grange-viz/releases/latest/download/appcast.xml` once a day,
so creating the release is what ships the update. Copies of 0.1.1 and 0.1.2 came before
Sparkle and poll nothing.

### One-time setup

- A "Developer ID Application" certificate in the login keychain.
- Notarization credentials: a `notarytool` keychain profile named `agent-grange-viz`

      xcrun notarytool store-credentials agent-grange-viz --apple-id <id> --team-id <team> --password <app-specific>

  or a profile that already exists under another name (`NOTARY_PROFILE=<name>`), or an App
  Store Connect API key (`NOTARY_KEY_ID`, `NOTARY_ISSUER_ID`, `NOTARY_KEY_FILE`).
- The Sparkle key, in the login keychain under the account `agent-grange-viz`. Its public
  half is `SUPublicEDKey` in `macos/Info.plist`:

      "$(scripts/sparkle_tools.sh)"/bin/generate_keys --account agent-grange-viz -p    # prints that public key

  Apps already installed take no feed that is not signed with this key, so if it is lost
  nothing can be offered to them again. Keep a copy of it somewhere safe:
  `generate_keys --account agent-grange-viz -x <file>` exports it.
  `SPARKLE_PRIVATE_KEY_FILE=<file>` signs with an exported key instead of the keychain's.
  It must be a file, not `-` or a pipe, though Sparkle's own tools take those: a release
  reads the key three times (to check it is the app's, to sign, to verify).
  The first time `generate_appcast` reads the key, macOS asks whether it may.
- `gh` logged in with push access to the repository.

### Each release

    echo 0.2.0 > VERSION
    $EDITOR release-notes/0.2.0.md       # what is new, written for people who use the app;
                                         # Sparkle's window is small: short paragraphs and - lists
    git add VERSION release-notes && git commit -m "Release 0.2.0"
    scripts/release.sh

`DRY_RUN=1 scripts/release.sh` builds with the Developer ID, zips and writes the appcast into
`dist/`, then stops: nothing is sent to Apple or GitHub, and nothing is tagged.

Before it builds anything, the script refuses a working tree that is not clean, a tag that
already exists, release notes that are missing, and a Sparkle key that is missing from the
keychain or is not the one in `Info.plist` (`scripts/check_sparkle_key.sh`; it asks for the
key by this app's account, since a keychain can hold another project's). A key given as a
file is held to the same: none of Sparkle's tools says a file's public half, so
`scripts/sparkle_public_key.sh` works it out. Which key that is, is decided once: the check
is given the same `--account` or `--ed-key-file` arguments the appcast will be signed with.
A key that is there and could not be read (a keychain prompt refused, say) is reported in
Sparkle's own words, not as a key that is missing.

After the build it looks in the copy it built for what it asked for: the update feed, the
app's key, and the two settings that make the app refuse an unsigned update. A copy without
its feed would pass everything after this, be published, and never be offered another
release. Then it refuses an appcast in which the zip or the feed came out unsigned (the zip
does when the key Sparkle's tool was given is not the one in `Info.plist`, the feed when the
app does not ask for a signed one), and one whose signature does not verify, with what
`sign_update` said about it. The tag is made last and removed again if publishing fails, so
a second run starts clean.

`swift build`'s own exit status decides whether the host compiled. What it prints goes to
`build/swift-build.log`, and all of it is shown when it fails.

`scripts/sparkle_tools.sh` says where Sparkle's tools are. Nothing is downloaded for them:
the package SwiftPM fetches for the build carries them beside the framework, under
`macos/.build/artifacts`, and the script resolves the packages first when a checkout has
never been built, or holds the tools of another version than is pinned. On every run it
checks each tool against the SHA-256 pinned in the script, whatever SwiftPM checked when it
downloaded them: `generate_appcast` is handed the private key every installed copy trusts.
It reads the pinned version from `Package.resolved` with awk alone. If the tools are missing
or refused after a resolve, run `swift package reset` in `macos/` (or remove `macos/.build`,
all of it): with only `artifacts` gone SwiftPM still believes the download is there.

The script, `scripts/sparkle_public_key.sh` and their tests are the same files as in
agent-frolic.

The repository is public: the notes, like everything else in it, use made-up names.
