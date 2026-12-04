# Answers a grange gave

Ten answers of the three routes of [`docs/openapi.yaml`](../../docs/openapi.yaml) that
agent-grange's own handler served over HTTP, from its route tests' fixture (its commit
`304e4d2`, 2026-12-03). The Tailscale daemon behind them was a stand-in whose answers have the
shape version 1.104.7 gave.

They are here so the viewer's reading is tested against what a grange really sends, and not
only against answers written by the same hand as the reader (`tests/test_live.py`).

| file | what it is |
|---|---|
| `mesh-empty.json` | `GET /v1/mesh` of a grange that has done nothing yet: three discovered addresses, every field that may be null is null |
| `mesh-afternoon.json` | one bound and healthy peer with a record, one failed with a timeout and no record, one unbound, a forgotten grange, and a refusal from a source that is no discovered address |
| `mesh-ahead-of-tag.json` | the same after a freshness poll, with the image ahead of the tag |
| `tailnet-first-read.json` | `GET /v1/tailnet` before any ping |
| `tailnet-with-pings.json` | one device with a ping that was answered, one with a ping that brought no pong, one never pinged |
| `tailnet-daemon-silent.json` | the daemon has stopped answering: not reachable, `no-socket`, the devices of the last read |
| `tailnet-plain-mode.json` | plain mode, where there is no sidecar |
| `ping-direct.json`, `ping-derp.json`, `ping-no-pong.json` | `POST /v1/tailnet/ping` |

Not among them, because that stand-in could not produce them honestly: a ping through a peer
relay, and a full answer with the sidecar logged out or cut off from its control server.

## From a real grange, with a real sidecar behind it

Four more, taken on 2026-12-04 from a running grange (agent-grange commit `adb4a72`) whose
sidecar is tailscale 1.104.7 on a headscale tailnet. Before they were kept, the teammates'
grange ids and hostnames were replaced with `teammate-1` and `teammate-2`, every address was
renumbered into `100.64.0.x`, and the relay's region code was written as `headscale`. Nothing
else was altered. Keep them in that form.

| file | what it is |
|---|---|
| `mesh-real-grange.json` | `GET /v1/mesh` 80 seconds after the grange started: one bound peer, a healthy successor with a record; one address that is discovered, times out and is bound to nobody; and the record once held for that teammate, expired and in the forget map |
| `tailnet-real-daemon.json` | `GET /v1/tailnet` at the same moment: two devices, both reached through the relay, each with its last ping |
| `ping-real-through-relay.json` | a ping that came back through the relay server |
| `ping-real-no-pong.json` | a ping to a device headscale lists as online, which never answered: 200, `ok` false, after two seconds |

What the real daemon showed that the stand-in had not: its version carries a build id after
the number; a device reached through the relay has no endpoint and can be listed online and
active with no handshake yet and nothing received; and a relayed ping has no endpoint, and the
relay's region id and code.
