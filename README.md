# 🐓 agent-grange-viz 📡📡📡

**See whether your team's granges are talking to each other, and where it breaks when one is not.**

Aaah!  A teammate's agents fell off your board an hour ago. Is their laptop shut? Is their
grange running an old image? Did their lead agent stop signing, or is it your own sidecar that
lost the network? The board cannot say: it only shows who is missing. agent-grange-viz is a desktop
viewer for macOS and Linux that watches the plane the status travels on, one column for every
teammate's grange and one row for every layer between you and them, so the first thing that
fails is the first red mark you read. (A grange is the hall a farming community meets in.)

It works alongside [agent-farm](https://github.com/djp3/agent-farm),
[agent-grange](https://github.com/djp3/agent-grange) and
[agent-frolic](https://github.com/djp3/agent-frolic): see
[below](#made-to-work-with-agent-farm-agent-grange-and-agent-frolic).

**[Download for Mac or Linux](https://github.com/djp3/agent-grange-viz/releases/latest)** ·
macOS 27+ on Apple silicon · Ubuntu 24.04, Linux Mint 22 or Debian 13 on amd64 · free and open
source

![agent-grange-viz on a made-up team of fourteen granges: the liveness and tailnet panels, a column for each grange with two of them breaking at gossip and one that carries another group, a strip under the grid with a cell for each lead agent that counts its agents by state, the diagnosis underneath, and under that the lead agents: each one's statement and its agents by name, then what the statements said, newest first](docs/screenshot.png)

### Where it breaks is where the column turns red

Every grange your sidecar can find gets a column, and every layer of the plane a row:
headscale, the tailnet path, gossip, the report your grange holds of theirs. A column is
green down to the first layer that fails. That cell is marked ✗, everything beneath it greys
out as its consequence, and one word under the column names it: `timeout`, `refused`, `503`,
`silent`, `expired`. [The verdicts](#the-verdicts) lists them all.

### A closed lid, an old image and a lead agent that stopped look different

They show in different places. A shut laptop: headscale still says online, and every exchange
times out. A grange on another version of the protocol: the tailnet is fine, and gossip is
refused with 409. An image behind the tag: 503 on everything. A grange that carries another
group breaks nothing, and its column says `other grp` in grey. A lead agent that stopped
breaks no column either, since its grange is as alive as before: in the strip under the grid
its mark turns amber, then its statement runs out and its agents leave the board. Below the
grid the diagnosis says each break in plain words, with the evidence, the requirement it comes
from, and whose move it is.

### Your own side, too

Your column is the first one. When your sidecar cannot reach headscale it turns amber and
says the tunnels already up still work. When nothing answers on the grange's port, the last
picture freezes, dimmed, and the app says that the port is all it reads, and where to look.
And when your grange's image is out of date, it is up but not running: it answers 503 to
everything and gossips with nobody. The app then says so, shows nothing the grange said
before, and gives the fix, `make update`.

### How many granges you reach, without opening the window

The title bar carries one 📡 for each teammate's grange whose report yours holds, up to ten.
The Dock, Mission Control and the window switcher show it too.

### Every cell explains itself

Hover any cell: its mark and what the mark says, then the exact numbers. Hover a row's name
for the key to that row.

### How many agents, and what they are doing

Under the grid is a strip with a cell for every lead agent: how many agents it lists, and how
many of them are waiting for their human, busy or idle. The first cell counts them all. A lead
agent is the program on a teammate's computer that signs the list of its agents and hands it
to a grange. No grange says which computer an agent runs on, so these cells are lead agents,
and do not stand under the columns.

### Who speaks for the agents, and what they said

Under the diagnosis are the lead agents, one to a row: how much of its statement's time is
used, how many agents it lists and who they are, those waiting first. Under them is what the
statements said as they reached your grange, newest first: an agent started or ended, one
began waiting for its human, went busy or went idle, a lead agent came onto the board or went
off it and took its agents along. Pick a lead agent (↑ ↓) and enter shows what your grange
holds of it, as the gossip message it would send.

### It only reads

It never puts anything to the grange, and it asks nothing of Docker: the grange's local
port is all it reads. The one thing it asks the grange to do is ping a teammate's sidecar, so
that the round trips on the screen are fresh. Watching your own
agents is still [agent-farm](https://github.com/djp3/agent-farm)'s job, and which pull request
each one is on is [agent-frolic](https://github.com/djp3/agent-frolic)'s: this app shows the
plane between them, and under the lead agents what travelled over it.

## Install

### On a Mac

1. Download `agent-grange-viz-<version>.zip` from the
   [latest release](https://github.com/djp3/agent-grange-viz/releases/latest), unzip it and
   drag `agent-grange-viz.app` to Applications.
2. Open it. The app is notarized, so it opens like any other download.

Updates take care of themselves: the app checks GitHub once a day and offers each new release
with its notes. **agent-grange-viz ▸ Check for Updates…** checks now. (Versions 0.1.1 and
0.1.2 came before this and check for nothing: from those, download the newer release by hand
once.)

You need macOS 27 (Golden Gate) or later on Apple silicon. To watch something real you also
need a grange running on this Mac ([agent-grange](https://github.com/djp3/agent-grange) 1.5.0
or later: `cd docker && make up`). Without one the app says so, and **Viewer ▸ Show the Demo** (⌘D)
shows a made-up team instead.

**On macOS 26 (Tahoe) or earlier?** The app carries its own copy of Python, and that copy is
built for macOS 27, so the app can't run on an earlier macOS: macOS refuses to open it and
says it needs macOS 27.0 or later. The viewer itself doesn't need macOS 27, so you can run it
from source in a terminal instead. Install Python 3.14 (python.org's installer runs on
earlier macOS versions), then:

    git clone https://github.com/djp3/agent-grange-viz.git && cd agent-grange-viz
    python3.14 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python main.py

Run that way, it has no window or menus of its own (`--demo` and `--port N` stand in for the
Viewer menu), it gets no automatic updates (`git pull` brings it up to date), and its
settings and log stay in that folder.

### On Linux

Releases from 0.1.9 on carry a package for Ubuntu 24.04, Linux Mint 22 and Debian 13 on amd64.
Download `agent-grange-viz_<version>_amd64.deb` from the
[latest release](https://github.com/djp3/agent-grange-viz/releases/latest), then:

    sudo apt install ./agent-grange-viz_<version>_amd64.deb

Open **agent-grange-viz** from the applications menu, or run `agent-grange-viz`
(`agent-grange-viz --demo` for a made-up team). What the Mac app has in its Viewer and View
menus is in the menu in the title bar. The Linux app has no updates of its own: install the
next `.deb` the same way.

On another Linux, run the viewer from source in a terminal, as above for an earlier macOS.

## The window

Under the title bar, from top to bottom:

- **The top line**: this Mac's grange (its id, tailnet address, group and cursor), and how
  many granges were found and how many are live. A grange that carries more than one group
  says which of them is shown, and `g` steps to the next. When the grange cannot be
  reached, or is not running, this line says that instead.
- **Two panels.** On the left, **liveness**: how long ago each grange was last heard from, as
  a dot on an axis from 0 to 60 seconds, the expiry wall at its end, with the slow ones named,
  what has no report and why, what expired, left, restarted or joined in the last five
  minutes, and how many lead agents are on the board, with the statement that expires next.
  On the right, **tailnet**: how many peers are reached directly and how many are
  relayed (through a DERP server, or through another device), by count and by bytes, the home
  relay, round trips on a log scale
  with the slowest named, recent path changes, and tailscaled's own health.
- **The grid**, under a double rule: a column for each grange, yours first and pinned. Where
  the grange says each one's place in the gossip ring (`GET /v1/mesh`; the demo has it), the
  others follow in that order: the ring successor, the neighbours, the repair pool, and the
  addresses outside the live set. The rows are below.
- **The verdict**: one word under each column.
- **The agents**, in a strip under the verdicts: a cell for every lead agent, with how many
  agents it lists and what state they are in. [Below](#the-agents).
- **The diagnosis**: every column that breaks or degrades, in plain words. Something only
  you can fix is yellow. Sources that are no teammate at all (a device without the grange's
  tag, refused by the identity check) are listed here too.
- **The lead agents**, in the rows left under the diagnosis: each one's statement and its
  agents by name, and then what the statements said, newest first.
  [Below](#the-lead-agents).
- **The raw gossip pane**, which enter opens beside the diagnosis and the lead agents: what
  your grange holds of the lead agent picked, as the gossip message it would send, in JSON.
  First what it puts on every message of the group, then its list of granges (the selected
  column's lit) and its digest of lead agents (the picked one's lit), then that lead agent's
  key entry and its statement with its agents. It
  is the grange's answer, not something the app worked out, so it can be held against what the
  rows above say. A key or a signature is shown by its two ends, with its length. One thing is
  taken out: the digest's entry for a lead agent whose key was removed, and the head of the
  pane then says how many it is without.
- **The bar at the foot**: the [keys](#keys), each one lit beside what it does, and at the
  far end what a column's three marks mean.

The title bar reads 🐓 agent-grange-viz and its version, then one 📡 for each teammate's
grange that is bound and whose report yours still holds, up to ten, so the Dock, Mission
Control and the window switcher show how many granges yours reaches. A grange is bound once
an exchange has named who answers at its address. Only `GET /v1/mesh` says either, so where
the grange has not answered it there are none. A teammate whose report has expired or
left has no dish, a teammate on two devices has one, and there are none while nothing answers
on the grange's port or its image is out of date.

### The rows

| row | first line | second line |
|-----|------------|-------------|
| **headscale** | a mark before each name: ● online, ○ offline, as headscale tells your sidecar; ★ is you | |
| **tailnet** | the path and its round trip in whole ms: ● direct, ○ through DERP, ✗ no path | seconds since the last WireGuard handshake (`>999s` past that) |
| **gossip** | ● how long since the last good exchange; ✗ why the last one failed (`409` another version of the protocol, or another super user for the group, `503` image out of date, `403` not a tagged grange, `t/o` no answer) and how long ago; ○ never tried; `· other grp` where its grange does not carry the group shown, which is no fault | exchanges sent ↑ and received ↓ |
| **report** | how long since the grange was last heard from, as a bar filling toward the 60 second expiry | its counter, or ↻ when it came back in the last minute |

In your own column the tailnet cell is your sidecar's state: ★ ok, ◐ it cannot reach
headscale, ✗ the grange cannot reach its socket, or it is logged out. While your sidecar
cannot answer, every other tailnet cell is last known, and greys out to say so.

A cell that reads `· not known` is one nothing can vouch for: its tip says why.

### The agents

A lead agent signs the list of its agents as a statement and puts it to a grange, and the
granges of its group pass it on. The strip has a cell for every lead agent of the group
shown, by id:

| line | what it says |
|------|--------------|
| first | a mark for how its statement stands, and its id: ● fresh, ◐ not signed again when it should have been, ○ none held |
| second | how many agents its statement lists |
| third | how many of them are in each state: ◐ waiting for their human, ● busy, ○ idle, and `·` for any other word a statement used |

With more than one lead agent the first cell is `all`: every agent on the board, counted the
same way. The cell of the lead agent picked (↑ ↓) is lit. More lead agents than the window is
wide scroll beside `all`, and the wheel over the strip scrolls them without picking another.
Agents are counted here and not named: their names are under the lead agents.

A statement stands until a time its lead agent signed, and a lead agent that is running signs
again well before then. So ◐ is the first sign that one has stopped: nothing has gone wrong
yet, and when the statement runs out its agents leave the board together.

### The lead agents

First the lead agents, one to a row: the same mark, the id, a bar for how much of its
statement's time is used, how many agents it lists, and who they are, those waiting first.
Where the row cannot hold them all it ends with how many more there are. A lead agent whose
key your grange remembers and of which it holds no statement is listed too, as `no statement
held`. One row is picked (↑ ↓), and the raw gossip pane shows that lead agent's message.

A group's super user can remove a lead agent's key. Your grange drops the statement that key
signed and remembers the removal, so that the old key is never taken again. A lead agent
whose key was removed is not shown anywhere: it has no row here, no cell in the strip, and
is not counted. It is listed again once the super user signs it a new key.

Under them, each line is one thing a statement said, with how long ago it reached your
grange, whose statement it was, a mark, the agent, and what happened:

| mark | what happened |
|------|---------------|
| `+` | an agent started, or a lead agent came onto the board with its agents |
| `−` | an agent ended |
| `◐` | an agent began waiting for its human |
| `●` | an agent went busy |
| `○` | an agent went idle |
| `✕` | a lead agent went off the board, and its agents with it: its statement expired, or its key was replaced or removed |

The marks are agent-farm's. A statement may use a state that is none of those three: such an
agent is drawn with `·`, and the state in words, as in `· pr-7 docs (compacting)`. A window
wide enough shows the changes in two or three columns, read downward. Nothing here is yellow,
the colour of what is yours to act on: no grange says whose a lead agent is, so the app does
not know which agents are yours.

The grange keeps no history, so the changes start when the app does: they are what differed
from one answer of `GET /v1/agents` to the next while the app was open. After your grange
restarts, its board filling again is not told as news. While your grange is not running the
pane shows no agents at all, like the rows above it. Opened before your grange has answered
for the first time, it says only that the lead agents are not known: no board has been read,
so it cannot say that there are none. It says the same of an older grange, whose board lists
no group. And until your grange has answered `GET /v1/mesh` it says nothing of keys: which
ones your grange remembers is for that route to say. A long diagnosis takes the rows it needs
first.

### The verdicts

| verdict | the column breaks at | what it means |
|---------|----------------------|---------------|
| `ok` | nowhere | every layer holds |
| `offline` | tailnet | headscale says the device is gone: laptop off, sidecar stopped, or removed |
| `timeout` | gossip | no exchange is answered; with headscale still saying online, a lid is probably shut |
| `refused` | gossip | it answers 409 or 403: another super user for the group, or not a tagged grange |
| `old proto` | gossip | its grange speaks an older version of the gossip protocol than yours, so the two refuse each other and nothing passes; its owner needs `make update` |
| `new proto` | gossip | its grange speaks a newer version than yours: yours is the old one, and yours to update (yellow) |
| `outdated` | gossip | it answers 503: its image is out of date, and they need `make update` |
| `silent` | report | its report is still held, and the grange has not been heard from for 45 seconds; the report expires at 60 |
| `expired`, `left` | report | the report went: it timed out, or their grange said it was leaving |
| `no report` | report | your grange exchanges with it and holds no report of it |
| `quiet` | (degraded) | a report that is late, not yet lost |
| `other grp` | (nothing breaks) | its grange carries another group and not the one shown, so the two exchange nothing about it; `other` in a narrow column |
| `unknown` | (not known) | your own grange is not running, or has not answered `GET /v1/mesh`, so only the tailnet row can be judged |

Your own column reads `you`, or in yellow what only you can fix: `stopped` (your image is out
of date), `fix me` (your grange has not gossiped in a while), `old proto` (your grange speaks
an older version of the protocol than a teammate's), `dup id` (another grange runs with your
id), or your sidecar's state.

In a narrow column a verdict is cut to fit: `t/o`, `refuse`, `503`, `gone`, `other`.

### Keys

| key | action |
|-----|--------|
| ← → | pick a column |
| shift+← shift+→, the wheel, the trackpad | scroll the columns when they do not all fit (yours stays pinned) |
| ↑ ↓ | pick a lead agent: its cell in the agents' strip and its row under the diagnosis |
| the wheel over the agents' strip | scroll its cells when they do not all fit, without picking another |
| enter | open or close the raw gossip pane for the lead agent picked, beside the diagnosis |
| shift+↑ shift+↓, page up, page down, the wheel over it | scroll the raw gossip pane while it is open |
| g | show the next group, where the grange carries more than one |
| t | order the columns by role, or by address (the order the gossip ring walks) |
| hover | a cell's mark, what it says, and the exact numbers; on a row's name, the key to the row |
| s | open the settings: the address and the port of the grange to read ([a grange somewhere else](#a-grange-somewhere-else)) |
| q | quit |

In the demo also: space pauses, `e` jumps to the next scripted moment, `+` and `-` change the
speed.

The bar at the foot of the window lists the keys the way agent-farm's and agent-frolic's do:
the key lit, what it does beside it, and `q Quit` last. `t` reads `By address` or `By role`,
whichever order it would change to. At the far end the bar says what the marks mean
(`● holds ◐ degraded ✗ breaks`), and in the demo that the data is made up. A window too
narrow for all of it loses that note first and then the keys least needed. `q Quit` always
stays.

The View menu changes the text size (⌘+ / ⌘-), picks any fixed-pitch font installed on the
Mac, and toggles font smoothing; the window remembers all of that with its size and place. Its
**Draw with Metal** has the graphics chip draw the text, which takes the window a tenth of the
processor's work. It is on; turn it off if the text ever looks wrong. On
Linux the menu in the title bar changes the text size (Ctrl++ / Ctrl+-), for as long as the
window is open.

### When your own grange is the problem

| what you see | what is happening | the fix |
|--------------|-------------------|---------|
| the last picture, dimmed, and "nothing answers on 127.0.0.1:7788" | the grange's port is closed: the containers are stopped, or the sidecar is and took the grange's network with it. The app cannot say which, since the port is all it reads; `docker compose ps` can | `cd docker && make up` |
| "the grange is not running", and *not known* in every row | its image is behind the tag, so it answers 503 to everything and gossips with nobody | `cd docker && make update` |
| your tailnet cell amber, `no control` | tailscaled cannot reach headscale; tunnels already up keep working | nothing, unless it lasts |
| your tailnet cell red, `no socket` | the grange cannot reach its sidecar's socket: discovery is frozen and incoming exchanges are refused | `docker compose logs tailscale`; `make up` if it stays wedged |
| your tailnet cell red, `logged out` | tailscaled is logged out: no tailnet at all | ask whoever runs headscale whether the node was removed, then `make up` |

While the grange is not running the app shows nothing it said before. Nothing keeps those
values up, and a report whose age stands still looks like one that is live. That goes for
the headscale and tailnet rows too: what your sidecar says reaches the app through the
grange, and the grange answers 503 to that as well.

## Where each row comes from

The app reads the grange's API and nothing else.

| route | what the app takes from it |
|-------|----------------------------|
| `GET /v1/agents` | the **agents** strip and the **lead agents**: for each group the grange carries, every lead agent it holds a statement of, with its agents by name and state and when the statement expires |
| `GET /health`, `GET /version` | your own column, and the screens for a grange that cannot be reached or is not running |
| `GET /v1/mesh` | each peer's **gossip** cell (last exchange, failure code, counts, its place in the ring) and its **report** (when it was last heard from, its counter), which address is bound to which id, which granges carry the group shown, whether a report that went away expired or left, and the lead agents whose keys the grange remembers |
| `GET /v1/tailnet` | the **headscale** row and the **tailnet** row: what your sidecar says of itself and of each teammate's device, relayed by the grange |
| `POST /v1/tailnet/ping` | the round trip in the tailnet row: the grange asks its sidecar for one ping when the app asks for one |
| `GET /v1/mesh/gossip` | the **raw gossip pane**: one lead agent's gossip message, asked for only while the pane is open, for the lead agent picked, once a second |

The app reads a grange of agent-grange 1.5.0, which speaks version 5 of the gossip protocol
and answers over an encrypted connection alone. A grange before 1.5.0 speaks plain HTTP, which
the app never does: the window says that what answers there does not speak TLS, and sends it
nothing. A grange that speaks another version of the protocol answers in another shape: the
diagnosis then says which version it speaks, and the rows the app cannot read from it say
*not known*. Where a grange has not answered a route
at all, the app asks again once a minute, and at once when the grange restarts; until then the
rows that route would fill read *not known*, and their tips say that this is why.

[docs/openapi.yaml](docs/openapi.yaml) is the specification of the routes; the contract
behind it is section 5.5 of agent-grange's requirements.
[docs/data-sources.md](docs/data-sources.md) is the survey that came before them.

**The demo** fills every row. `--demo` (or **Viewer ▸ Show the Demo**) runs a made-up team of
fourteen granges and sixteen lead agents through a four-minute loop: a lid closes, a path
falls back to DERP, a private build carries another group, a lead agent's key is replaced, a
teammate joins, a lead agent stops and its statement runs out, a grange restarts, a device
without the tag knocks, an image goes stale, headscale becomes unreachable, the grange loses
its sidecar's socket, and the sidecar container stops. Every loop after the first begins
with a removal: the teammate who joined has left, the key of her lead agent is removed, and
that lead agent is shown nowhere until she joins again. A statement stands for a minute there,
so that one loop shows it running out; a real lead agent's stands for five. Every name and
number in it is invented, and the screen says so.

## What it reads, and what it never does

- **The grange's API**, on `127.0.0.1` and port 7788 unless the settings name another address
  or another port: the routes above, each over an encrypted connection to the grange whose
  fingerprint you confirmed, and each signed. It never sends `PUT /v1/statement` or
  `PUT /v1/key`: those are a lead agent's voice and a super user's, and the app has none. Its
  one `POST` asks the grange for a ping to one
  teammate's sidecar. A packet goes out, and nothing the grange holds changes but the last
  result it keeps for that device.
- **Not Docker.** Up to 0.1.7 the app asked the Docker socket about the two containers and
  ran `tailscale` inside the sidecar. It no longer does: all it knows of the sidecar comes
  through the grange. The settings `use_docker` and `docker_socket` and the flag
  `--no-docker` are gone with it. A settings file that still has the two keys loads as
  before, and they are passed over.
- **GitHub, once a day**, to ask whether there is a newer release. That is the Mac app's
  update check; a run from source makes none. The request names the app and its version, and
  nothing about your granges goes with it.
- **Nothing else.** It sends none of what it reads anywhere, and keeps no history on disk:
  what the panels count is held in memory while the app is open.

## Made to work with agent-farm, agent-grange and agent-frolic

agent-grange-viz is the fourth of four programs for teams where coding agents do much of the
work. Each of the other three works without it:

- **[agent-farm](https://github.com/djp3/agent-farm)** watches the agents on your computer: which
  are at work, which are idle, and which are waiting for you.
- **[agent-grange](https://github.com/djp3/agent-grange)** carries that between computers. Each
  person runs one. A lead agent signs the list of its agents and puts it to a grange, and the
  granges of a team pass what they hold on to each other over a private network.
- **[agent-frolic](https://github.com/djp3/agent-frolic)** puts it on the pull requests:
  whose agents are on which one, beside who each pull request waits on.
- **agent-grange-viz** watches the plane the other three depend on: whether each grange can
  be reached, by what path, how lately it was heard from, what was refused, and what the lead
  agents said as it arrived. It shows no pull requests.

```
   your computer                                  a teammate's computer

   agent-farm ──▶ agent-grange ◀──────────────▶ agent-grange ◀── agent-farm
                    │      ▲                          │
                    ▼      └── agent-grange-viz       ▼
               agent-frolic        (reads only)  agent-frolic
```

## Files and logs

| what | on a Mac | on Linux |
|------|----------|----------|
| settings | `~/Library/Application Support/agent-grange-viz/settings.json` | `~/.config/agent-grange-viz/settings.json` |
| log | `~/Library/Logs/agent-grange-viz/agent-grange-viz.log` | `~/.local/state/agent-grange-viz/agent-grange-viz.log` |

On Linux, `XDG_CONFIG_HOME` and `XDG_STATE_HOME` name other folders when they are set. Run from
a checkout, both stay next to the code instead (`settings.json`, `logs/`), ignored by git.
**Open Log Folder**, in the menu, opens the log's, and on the Mac **Viewer ▸ Reveal Settings
File** the other.

The log records what changed about reaching the grange and its sidecar, why anything failed,
and any crash; never who is on the board, nor any agent's name. If the viewer inside the window ever stops, the
window says so and **Restart Viewer** in the menu (⌘R, or Ctrl+Shift+R on Linux) starts it again.

The settings file holds which grange is read, the fingerprint you confirmed for each grange,
and the name of the key file the calls are signed with, and no secret: the key's passphrase is
kept in the system's own store (the Keychain on the Mac, the desktop's keyring on Linux) and
in no file of the app's.

| key | default | meaning |
|-----|---------|---------|
| `grange_host` | `127.0.0.1` | the address of the grange to read: an IP address or a host's name |
| `grange_port` | `7788` | its port there (1 to 65535) |
| `grange_tls_keys` | `{}` | the fingerprint you confirmed for each grange, by its address and port: `{"127.0.0.1:7788": "sha256:…"}`. The settings screen writes it |
| `grange_key_file` | `` | the file of the read-only agent's private key the viewer signs its calls with; empty for none |

A key the file gets wrong is ignored, and the default used. So is a key the app no longer
has.

### The grange's fingerprint

Every connection to a grange is encrypted: TLS 1.3, with a key exchange that holds against a
quantum computer as well (X25519MLKEM768), and no plain HTTP to fall back to. No authority
vouches for a grange. Each has a key of its own, made at its first start, and the hash of
that key is its **fingerprint**: `sha256:` and 64 digits. The viewer holds each address it
reads to one fingerprint, as `ssh` holds a host to its key.

1. **The first time**, the viewer sends the grange nothing. The window says that it shows a
   fingerprint nobody has confirmed, and `s` opens the settings, which show it.
2. **Compare it** with the one the grange printed: `make up` prints its TLS key in
   agent-grange, and `make info` prints it again. For a grange on another computer, compare it
   with the one its user sent you, by a way nobody on the network can change: in person, by
   voice, or in a message you both trust.
3. **Confirm it**, with the button under it (Tab reaches it, Enter presses it). From then on
   the viewer reads that grange, sends nothing to whatever shows another fingerprint at its
   address, and does not ask again.

If the grange at an address shows **another fingerprint** later, the viewer sends it nothing,
and the window and the settings show both: the one you confirmed, and the one shown now.
Either the grange has a new key (`make new-tls-key`, or its volume was lost) or something
else answers there, and the viewer cannot tell which. It looks again by itself, and goes on
once the confirmed one is back. **Forget the old one**, in the settings, only when the
grange's user says the key is new; the new one is then shown to compare and confirm, as the
first was.

A fingerprint is no secret. What is confirmed is kept in the settings file, by address and
port, in the form agent-farm and agent-frolic keep theirs.

### The key the viewer signs with

A grange answers no call that is not signed, the ones that only read included, and the
viewer makes none without a key. It signs as a **read-only agent**: a name your group's super
user makes a key for, which a grange lets read and never write. Until it has that key open,
the window says that it sends the grange nothing, and why.

1. The super user makes the key, in agent-grange: `make new-key ID=<name> READ_ONLY=1`. Two
   files come of it, `<name>-private.pem` and `<name>-entry-<serial>.json`, and both are
   handed to you with the key's passphrase. Keep the two files in one folder.
2. `s` opens the settings. Type the key file's path, and Enter. The viewer finds the entry
   file beside it, which says whose key it is, and asks for the passphrase.
3. Type the passphrase, and Enter. The line under the two fields then says who the viewer
   signs as: the agent's name, its group and the key's serial, all read from the entry file.

The passphrase is typed once. It is kept in the Keychain, or the desktop's keyring, and read
from there each time the viewer starts; it is never written to the settings file or the log.
On Linux the keyring is reached through `secret-tool` (the `libsecret-tools` package, which
the app's package recommends); without it the passphrase is asked for at each start.

Only a read-only agent's key is taken. A lead agent's key, which can put agents on a board, is
turned away by its entry file. So is any key with no entry file beside it, which is what a
super user's key is: the viewer only reads, and is not where a key that can write should lie.

### A grange somewhere else

The viewer reads the grange of the computer it runs on until it is told another: one on your
network, one in a container beside the viewer's, one at the near end of a tunnel. There are
two ways to tell it.

- **In the window.** `s` opens the settings. Type the address, or the port, and Enter saves
  it. The viewer goes over to that grange at once, and the line under the two fields says
  whether anything answers there.
- **In the environment**, for one run, with the file left as it is:

      AGENT_GRANGE_VIZ_GRANGE=192.168.1.20          another address, the port as the settings have it
      AGENT_GRANGE_VIZ_GRANGE=192.168.1.20:17981    another address and another port
      AGENT_GRANGE_VIZ_GRANGE=:17981                another port
      AGENT_GRANGE_VIZ_GRANGE=[fd7a::5]:7788        an IPv6 address is in brackets before a port

  It wins over the settings as the viewer starts, and the settings screen says what was taken
  from it: without the brackets, `::1:7788` is one address and no port. `--port N`, from a
  checkout, still names another port.

Either way an address may begin with `https://`, which is how a grange is read whether that is
said or not. One that begins with `http://` is refused.

A grange opens its port to its own computer only, until its user opens it further:
`GRANGE_PUBLISH_ADDRESS` in the grange's `.env` names the address of its computer the port is
published on. Give the viewer that address. What passes is encrypted, and the viewer sends
nothing until the grange there has shown the fingerprint you confirmed, so nobody on the way
reads what this window shows, and nothing else at that address is taken for the grange. Have
its user send you the fingerprint first (see [The grange's fingerprint](#the-granges-fingerprint)).

A tunnel brings a grange's port to you where it is not opened, and asks who you are:

    ssh -N -L 17788:127.0.0.1:7788 you@the-other-computer

While that runs the grange is at `127.0.0.1`, port `17788`, and its fingerprint is confirmed
for that address and port. Whichever way it is reached, what the viewer calls yours is then
that grange's, and the fixes it names are for the computer that grange runs on. Its clock need
not agree with yours: the time a statement has left is held against the grange's own clock,
which each of its answers is stamped with.

The Mac app has to be let onto your network to read a grange there. macOS asks the first
time the app reaches an address on your Wi-Fi or Ethernet, and shows the app's reason.
Without that leave macOS keeps the app's calls from going out, and the window says that
nothing answers. The switch is in System Settings ▸ Privacy & Security ▸ Local Network. A
grange on this Mac needs no leave. Nor does one at the end of a tunnel or a VPN, nor the
viewer run from a terminal.

## How it works

The grange answers on a local port. `GET /v1/agents` is held open on the grange's cursor for
a second at a time, so a change arrives at once and the ages stay fresh; `GET /health` is
read every two seconds, and `GET /v1/mesh` with it. `GET /v1/tailnet` is read every two
seconds on a thread of its own, because the grange may wait that long on its sidecar before
it answers.

The sidecar is reached through the grange and no other way. The grange reads it when the
app asks, and sends a ping only when the app asks: one a second, to each online device in
turn. So a grange nobody is watching does no more work than it did before these routes.

What the grange keeps no history of, the app works out from one reading to the next: an agent
that is in one answer of `GET /v1/agents` and not in the next ended, a lead agent that goes off
the board within a few seconds of its statement's time expired and one that goes earlier had
its key replaced or removed (`GET /v1/mesh` says which), and a path that changes between direct
and relayed is an event. It remembers
five minutes of those, in memory only.

The app is a Python program (Textual) running inside a native window (SwiftTerm), the way
agent-farm and agent-frolic are; see [DEVELOPMENT.md](DEVELOPMENT.md) to run it from source,
build the app or cut a release.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

The icon is this project's own drawing and is under the same license.
