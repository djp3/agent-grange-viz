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

## A grange alone on `proto` 2

Two more from a real grange, taken on 2026-12-23 from a developer's grange running
agent-grange's `develop` (`0e29b0e`) about 80 seconds after it started, while its five teammates
were still on `proto` 1. Scrubbed as the four above: the teammates' hostnames became
`grange-teammate-1` to `grange-teammate-5`, every address was renumbered into `100.64.0.x`, the
relay's region code was written `headscale`, and `superuser_public_key_hash` was replaced with
the example hash of agent-grange's requirements (4.4). Nothing else was altered.

| file | what it is |
|---|---|
| `mesh-real-alone-on-proto-2.json` | `GET /v1/mesh`: `proto` 2, five discovered addresses and none bound, one teammate answering 409 `proto 2, this grange speaks 1`, and this grange's own refusal of that teammate, `proto 1, this grange speaks 2` |
| `tailnet-real-online-tagged.json` | `GET /v1/tailnet` at the same moment, with the two newer fields `online` and `tagged`: five devices, one online, four offline |

What they showed: a teammate on the older version answers and is refused in the same words
with the two numbers changed round, and a teammate that is offline says nothing, so its version
is not known. Every peer has `id` null, `record` null and `failed` true.

## The gossip route, from a real grange on `proto` 2

Three more, taken on 2026-12-23 from the same developer's grange running agent-grange's
`develop` (`0e29b0e`), about 80 seconds after it started. Before they were kept, every agent's
`name` was replaced with a sample name, the same real name always giving the same sample, and
`superuser_public_key_hash` with the example hash of agent-grange's requirements (4.4). `owner`
and `state` are as they were. Nothing else was altered. Keep them in that form.

| file | what it is |
|---|---|
| `gossip-real-own-id.json` | `GET /v1/mesh/gossip?grange=djp3`, the grange's own id: one digest entry and one body with eleven agents and `"key": null` |
| `gossip-real-no-record-held.json` | the same route for an id it holds no record for: 200, the digest, `"records": []` |
| `gossip-real-400.json` | the route with no `grange`: the body of the 400 |

What the real grange showed: three of the eleven agents have the same `name` (three sessions
under one name), so names are not unique within a record. The grange was alone on `proto` 2,
its teammates being on `proto` 1, so its digest has one entry, its own. The digest's entry and
the body agree, as R5.36 says.

Not among them, because that grange could not produce them yet: an answer whose body has a key
entry, and one for another grange's record.

These three were taken before agent-grange gave a gossip message a seventh field,
`key_entries` (its `2ce8d7c`), so they have six. `docs/openapi.yaml` describes seven.
