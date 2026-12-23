# 🐓 agent-grange-viz 📡📡📡

**See whether your team's granges are talking to each other, and where it breaks when one is not.**

Aaah!  A teammate's agents fell off your board an hour ago. Is their laptop shut? Is their
grange running an old image? Did their farm stop reporting, or is it your own sidecar that lost
the network? The board cannot say: it only shows who is missing. agent-grange-viz is a desktop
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

![agent-grange-viz on a made-up team of thirteen granges: the liveness and tailnet panels, a column for each grange with three of them breaking at gossip and one at its farm, the diagnosis underneath, and under that the farm news: what each grange's farm reported, newest first](docs/screenshot.png)

### Where it breaks is where the column turns red

Every grange your sidecar can find gets a column, and every layer of the plane a row:
headscale, the tailnet path, gossip, the record your grange holds, their farm. A column is
green down to the first layer that fails. That cell is marked ✗, everything beneath it greys
out as its consequence, and one word under the column names it: `timeout`, `refused`, `503`,
`silent`, `expired`, `no farm`. [The verdicts](#the-verdicts) lists them all.

### A closed lid, an old image and a silent farm look different

They break at different heights. A shut laptop: headscale still says online, and every
exchange times out. A build on another group: the tailnet is fine, and gossip is refused with
409. An image behind the tag: 503 on everything. A farm that stopped: the grange is alive and
flags its own farm stale. Below the grid the diagnosis says each one in plain words, with the
evidence, the requirement it comes from, and whose move it is.

### Your own side, too

Your column is the first one. When your sidecar cannot reach headscale it turns amber and
says the tunnels already up still work. When nothing answers on the grange's port, the last
picture freezes, dimmed, and the app says that the port is all it reads, and where to look.
And when your grange's image is out of date, it is up but not running: it answers 503 to
everything and gossips with nobody. The app then says so, shows nothing the grange said
before, and gives the fix, `make update`.

### How many granges you reach, without opening the window

The title bar carries one 📡 for each teammate's grange whose record yours holds, up to ten.
The Dock, Mission Control and the window switcher show it too.

### Every cell explains itself

Hover any cell: its mark and what the mark says, then the exact numbers. Hover a row's name
for the key to that row.

### What the farms are saying, as it arrives

Under the diagnosis is the farm news: what each grange's farm reported, newest first, with how
long ago it reached your grange. An agent started or ended, one began waiting for its human,
went busy or went idle, a teammate's grange came onto the board or went off it and took its
agents along. Pick a teammate's column and it becomes that grange's agents by name, and its
own changes.

### It only reads

It never pushes anything to the grange, and it asks nothing of Docker: the grange's local
port is all it reads. The one thing it asks the grange to do is ping a teammate's sidecar, so
that the round trips on the screen are fresh. Watching your own
agents is still [agent-farm](https://github.com/djp3/agent-farm)'s job, and which pull request
each one is on is [agent-frolic](https://github.com/djp3/agent-frolic)'s: this app shows the
plane between them, and in the farm news what travelled over it.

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
need a grange running on this Mac ([agent-grange](https://github.com/djp3/agent-grange):
`cd docker && make up`). Without one the app says so, and **Viewer ▸ Show the Demo** (⌘D)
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
  many granges were found and how many are live. When the grange cannot be
  reached, or is not running, this line says that instead.
- **Two panels.** On the left, **liveness**: every record's seen age as a dot on an axis from
  0 to 60 seconds, the expiry wall at its end, with the slow ones named, what has no record
  and why, what expired, left, restarted or joined in the last five minutes, and the oldest
  farm age. On the right, **tailnet**: how many peers are reached directly and how many are
  relayed (through a DERP server, or through another device), by count and by bytes, the home
  relay, round trips on a log scale
  with the slowest named, recent path changes, and tailscaled's own health.
- **The grid**, under a double rule: a column for each grange, yours first and pinned. Where
  the grange says each one's place in the gossip ring (`GET /v1/mesh`; the demo has it), the
  others follow in that order: the ring successor, the neighbours, the repair pool, and the
  addresses outside the live set. The rows are below.
- **The verdict**: one word under each column.
- **The diagnosis**: every column that breaks or degrades, in plain words. Something only
  you can fix is yellow. Sources that are no teammate at all (a device without the grange's
  tag, refused by the identity check) are listed here too.
- **The farm news**, in the rows left under the diagnosis: what each grange's farm reported,
  newest first. [Below](#the-farm-news).
- **The raw gossip pane**, which enter opens beside the diagnosis and the farm news: what your
  grange holds of the selected column's grange, as the gossip message it would send, in JSON.
  First the header it puts on every message, then its digest (one entry for each grange it
  holds a record for, the selected one's lit), then that grange's record with its agents. It
  is the grange's answer, not something the app worked out, so it can be held against what the
  rows above say. A key or a signature is shown by its two ends, with its length.
- **The bar at the foot**: the [keys](#keys), each one lit beside what it does, and at the
  far end what a column's three marks mean.

The title bar reads 🐓 agent-grange-viz and its version, then one 📡 for each teammate's
grange that is bound and whose record yours still holds, up to ten, so the Dock, Mission
Control and the window switcher show how many granges yours reaches. A grange is bound once
an exchange has named who answers at its address. Only `GET /v1/mesh` says that, so where the
grange has not answered it a record held is enough. A teammate whose record has expired or
left has no dish, a teammate on two devices has one, and there are none while nothing answers
on the grange's port or its image is out of date.

### The rows

| row | first line | second line |
|-----|------------|-------------|
| **headscale** | a mark before each name: ● online, ○ offline, as headscale tells your sidecar; ★ is you | |
| **tailnet** | the path and its round trip in whole ms: ● direct, ○ through DERP, ✗ no path | seconds since the last WireGuard handshake (`>999s` past that) |
| **gossip** | ● how long since the last good exchange; ✗ why the last one failed (`409` another group or protocol, `503` image out of date, `403` not a tagged grange, `t/o` no answer) and how long ago; ○ never tried | exchanges sent ↑ and received ↓ |
| **record** | the seen age as a bar filling toward the 60 second expiry | `r` rev and `c` counter, or ↻ after a restart |
| **farm** | their farm's age as a bar filling toward the 60 seconds at which it is called stale | how many agents it reports |

In your own column the tailnet cell is your sidecar's state: ★ ok, ◐ it cannot reach
headscale, ✗ the grange cannot reach its socket, or it is logged out. While your sidecar
cannot answer, every other tailnet cell is last known, and greys out to say so.

A cell that reads `· not known` is one nothing can vouch for: its tip says why.

### The farm news

Each line is one thing a farm reported, with how long ago it reached your grange, whose farm
it was (`you` for your own), a mark, the agent, and what happened:

| mark | what happened |
|------|---------------|
| `+` | an agent started, or a grange came onto the board with its agents |
| `−` | an agent ended |
| `◐` | an agent began waiting for its human; yellow while it is one of yours and still waiting for you |
| `●` | an agent went busy |
| `○` | an agent went idle |
| `✕` | a grange went off the board, and its agents with it: it expired, or it left |

The marks are agent-farm's. With your own column picked the pane holds every grange's news;
pick another column (← →) and it holds that grange's agents now, by name, those waiting
first, and then its own changes. Where the line cannot hold them all it ends with how many
more there are. A farm may report a state that is none of those three: such an agent is
drawn with `·`, and the state in words, as in `· pr-7 docs (compacting)`. A window wide enough
shows the news in two or three columns, read downward.

The grange keeps no history, so the news starts when the app does: it is what changed from
one answer of `GET /v1/agents` to the next while the app was open. A grange that restarts,
yours or a teammate's, ends and starts nobody: until its farm reports again, what that farm
says is not known, and only what really changed meanwhile is news. A grange that joins is
told when its farm is first heard, with its agents. While your grange is not running the pane
shows no agents at all, like the rows above it. Opened before your grange has answered for
the first time, it says only that the news is not known: no board has been read, so it
cannot say that there was no news. A long diagnosis takes the rows it needs first.

### The verdicts

| verdict | the column breaks at | what it means |
|---------|----------------------|---------------|
| `ok` | nowhere | every layer holds |
| `offline` | tailnet | headscale says the device is gone: laptop off, sidecar stopped, or removed |
| `timeout` | gossip | no exchange is answered; with headscale still saying online, a lid is probably shut |
| `refused` | gossip | it answers 409 or 403: another group, or not a tagged grange |
| `old proto` | gossip | its grange speaks an older version of the gossip protocol than yours, so the two refuse each other and no record passes; its owner needs `make update` |
| `new proto` | gossip | its grange speaks a newer version than yours: yours is the old one, and yours to update (yellow) |
| `outdated` | gossip | it answers 503: its image is out of date, and they need `make update` |
| `silent` | record | its record is still held and has not been refreshed for 45 seconds; it expires at 60 |
| `expired`, `left`, `gone` | record | the record went: it timed out, their grange said goodbye, or (where only `GET /v1/mesh` could tell) one of the two |
| `no body` | record | a device with the grange's tag, and no record for it |
| `no farm` | farm | their grange is alive and their agent-farm has stopped reporting to it |
| `quiet`, `farm` | (degraded) | a record or a farm that is late, not yet lost |
| `unknown` | (not known) | your own grange is not running, so only the tailnet row can be judged |

Your own column reads `you`, or in yellow what only you can fix: `stopped` (your image is out
of date), `fix me` (your grange has not gossiped in a while), `no farm`, `dup id` (another
grange runs with your id), or your sidecar's state.

In a narrow column a verdict is cut to fit: `t/o`, `refuse`, `503`, `gone`, `farm`.

### Keys

| key | action |
|-----|--------|
| ← → | pick a column; the farm news follows it |
| shift+← shift+→, the wheel, the trackpad | scroll the columns when they do not all fit (yours stays pinned) |
| enter | open or close the raw gossip pane for the selected column, beside the diagnosis |
| ↑ ↓, page up, page down, the wheel over it | scroll the raw gossip pane while it is open |
| t | order the columns by role, or by address (the order the gossip ring walks) |
| hover | a cell's mark, what it says, and the exact numbers; on a row's name, the key to the row |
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
values up, and a record whose age stands still looks like one that is live. That goes for
the headscale and tailnet rows too: what your sidecar says reaches the app through the
grange, and the grange answers 503 to that as well.

## Where each row comes from

The app reads the grange's local port and nothing else.

| route | what the app takes from it |
|-------|----------------------------|
| `GET /v1/agents` | the **record** row's bar (how long since each record was refreshed), the **farm** row (farm age, the stale flag, the agent count) and the **farm news** (each farm's agents by name and state) |
| `GET /health`, `GET /version` | your own column, and the screens for a grange that cannot be reached or is not running |
| `GET /v1/mesh` | each peer's **gossip** cell (last exchange, failure code, counts, its place in the ring), rev and counter, which address is bound to which id, and whether a record that went away expired or left |
| `GET /v1/tailnet` | the **headscale** row and the **tailnet** row: what your sidecar says of itself and of each teammate's device, relayed by the grange |
| `POST /v1/tailnet/ping` | the round trip in the tailnet row: the grange asks its sidecar for one ping when the app asks for one |
| `GET /v1/mesh/gossip` | the **raw gossip pane**: one grange's gossip message, asked for only while the pane is open, for the selected column, once a second |

The last four are newer than the others, and an agent-grange from before them answers 404.
The app then asks again once a minute, and at once when the grange restarts. Until a grange
answers, the rows a route would fill read *not known*, and their tips say that this is why;
they fill in the moment it answers. With such a grange the record and farm rows and the farm
news still show.

[docs/openapi.yaml](docs/openapi.yaml) is the specification of the routes; the contract
behind it is section 5.5 of agent-grange's requirements.
[docs/data-sources.md](docs/data-sources.md) is the survey that came before them.

**The demo** fills every row. `--demo` (or **Viewer ▸ Show the Demo**) runs a made-up team of
thirteen granges through a four-minute loop: a lid closes, a path falls back to DERP, a
private build is refused, a teammate joins, a farm goes quiet, a grange restarts, a device
without the tag knocks, an image goes stale, headscale becomes unreachable, the grange loses
its sidecar's socket, and the sidecar container stops. Every name and number in it is
invented, and the screen says so.

## What it reads, and what it never does

- **The grange's local API**, on `127.0.0.1` and the port in the settings (7788 unless you
  changed `GRANGE_PORT`): the routes above. It never sends `PUT /v1/farm`: that is
  agent-farm's voice, and the app has none. Its one `POST` asks the grange for a ping to one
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
  person runs one. Their agent-farm reports to it, and the granges of a team pass what they
  know on to each other over a private network.
- **[agent-frolic](https://github.com/djp3/agent-frolic)** puts it on the pull requests:
  whose agents are on which one, beside who each pull request waits on.
- **agent-grange-viz** watches the plane the other three depend on: whether each grange can
  be reached, by what path, how fresh its record is, what was refused, and what the farms
  reported as it arrived. It shows no pull requests.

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

The settings file holds one thing, and no secret (the app has none):

| key | default | meaning |
|-----|---------|---------|
| `grange_port` | `7788` | the grange API port (1 to 65535) |

To connect to a grange on another machine, put its hostname or IP in `.env` next to the
checkout's `settings.json` (or in `~/Library/Application Support/agent-grange-viz/.env` for
the bundled Mac app, or `${XDG_CONFIG_HOME:-~/.config}/agent-grange-viz/.env` for the
Linux package):

```dotenv
GRANGE_HOST=192.168.1.20
```

The default is `127.0.0.1`. A `GRANGE_HOST` process environment variable takes precedence;
`AGENT_GRANGE_VIZ_ENV` can point at a different `.env` file. The file is read at startup and
is not written or managed by the app. Make sure the grange API is reachable at that host and
configured port.

A key the settings file gets wrong is ignored, and the default used. So is a key the app no longer
has.

### A grange on another computer

The viewer reads the grange of the computer it runs on, and no other. The grange answers on
127.0.0.1 only, since its local API asks for no login. To look at the grange of another
computer, bring its port here through SSH, which does ask:

    ssh -N -L 17788:127.0.0.1:7788 you@the-other-computer

While that runs, set `grange_port` to `17788` and restart the viewer, or run
`python main.py --port 17788` from a checkout. What the viewer calls yours is then the other
computer's.

## How it works

The grange answers on a local port. `GET /v1/agents` is held open on the grange's cursor for
a second at a time, so a change arrives at once and the ages stay fresh; `GET /health` is
read every two seconds, and `GET /v1/mesh` with it. `GET /v1/tailnet` is read every two
seconds on a thread of its own, because the grange may wait that long on its sidecar before
it answers.

The sidecar is reached through the grange and no other way. The grange reads it when the
app asks, and sends a ping only when the app asks: one a second, to each online device in
turn. So a grange nobody is watching does no more work than it did before these routes.

What the grange keeps no history of, the app works out from one reading to the next: where
`GET /v1/mesh` has not answered, a record that disappears close to the 60 second limit
expired, and one that disappears early left; a path that changes between direct and relayed
is an event. It remembers five minutes of those, in memory only.

The app is a Python program (Textual) running inside a native window (SwiftTerm), the way
agent-farm and agent-frolic are; see [DEVELOPMENT.md](DEVELOPMENT.md) to run it from source,
build the app or cut a release.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

The icon is this project's own drawing and is under the same license.
