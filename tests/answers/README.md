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
