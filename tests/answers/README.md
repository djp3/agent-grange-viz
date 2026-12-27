# Answers a grange gave

Answers of the routes of [`docs/openapi.yaml`](../../docs/openapi.yaml), kept so the viewer's
reading is tested against what a grange sends, and not only against answers written by the same
hand as the reader (`tests/standins.py`).

The viewer reads a grange of agent-grange 1.3.0, which speaks `proto` 4. What a grange says of
the mesh changed shape with release 1.2.0; what it relays of its sidecar did not. So the answers
of `GET /v1/tailnet` and of the ping here are from granges before 1.2.0 and are still what one
sends, and the answers of `GET /v1/mesh` and `GET /v1/mesh/gossip` are the examples of the
requirements for 1.2.0, and two for 1.3.0 that show a removed key, until a real grange's
answers are kept beside them.

## The sidecar's routes, from agent-grange's own handler

Seven answers that agent-grange's handler served over HTTP, from its route tests' fixture (its
commit `304e4d2`, 2026-12-03). The Tailscale daemon behind them was a stand-in whose answers
have the shape version 1.104.7 gave.

| file | what it is |
|---|---|
| `tailnet-first-read.json` | `GET /v1/tailnet` before any ping |
| `tailnet-with-pings.json` | one device with a ping that was answered, one with a ping that brought no pong, one never pinged |
| `tailnet-daemon-silent.json` | the daemon has stopped answering: not reachable, `no-socket`, the devices of the last read |
| `tailnet-plain-mode.json` | plain mode, where there is no sidecar |
| `ping-direct.json`, `ping-derp.json`, `ping-no-pong.json` | `POST /v1/tailnet/ping` |

Not among them, because that stand-in could not produce them honestly: a ping through a peer
relay, and a full answer with the sidecar logged out or cut off from its control server.

## The sidecar's routes, from a real grange with a real sidecar behind it

Three taken on 2026-12-04 from a running grange (agent-grange commit `adb4a72`) whose sidecar
is tailscale 1.104.7 on a headscale tailnet, and one on 2026-12-23 from a grange of
agent-grange's `develop` (`0e29b0e`). Before they were kept, the teammates' hostnames were
replaced with `grange-teammate-1` and so on, every address was renumbered into `100.64.0.x`, and
the relay's region code was written as `headscale`. Nothing else was altered. Keep them in that
form.

| file | what it is |
|---|---|
| `tailnet-real-daemon.json` | `GET /v1/tailnet`, 80 seconds after the grange started: two devices, both reached through the relay, each with its last ping |
| `ping-real-through-relay.json` | a ping that came back through the relay server |
| `ping-real-no-pong.json` | a ping to a device headscale lists as online, which never answered: 200, `ok` false, after two seconds |
| `tailnet-real-online-tagged.json` | `GET /v1/tailnet` with the two fields `online` and `tagged`: five devices, one online, four offline |

What the real daemon showed that the stand-in had not: its version carries a build id after
the number; a device reached through the relay has no endpoint and can be listed online and
active with no handshake yet and nothing received; and a relayed ping has no endpoint, and the
relay's region id and code.

## The mesh and the gossip message: the examples of the requirements, for agent-grange 1.2.0

No answer of a real 1.2.0 grange exists yet. These four are the example answers of section 5.5
of agent-grange's requirements (its `docs/requirements.md`, as of 2026-12-23), written out as
files, so that the viewer's reading is tested against the text it was written to. When a real
1.2.0 grange has answered, keep its answers beside these, scrubbed as the sidecar's are: names
replaced, addresses renumbered, the relay's region code written `headscale`.

| file | what it is |
|---|---|
| `mesh-1.2-example.json` | `GET /v1/mesh` of the group `default`, as the section shows it: the grange `djp3`, 4063.5 seconds after it started. Two of its eleven `peers` are written out: alice, as the answer shows her, and frank, as example 3 describes him, with his laptop shut: offline, marked failed, `outside`, no entry held, and listed in `forgotten` |
| `gossip-1.2-statement-held.json` | `GET /v1/mesh/gossip?lead_agent=alice-web`, the answer the section shows: the list of granges, the digest, her lead agent's key entry (4.4) and its statement (4.5) |
| `gossip-1.2-key-and-no-statement.json` | the same for `bob-docs`, whose last statement has expired: his key entry, and `"lead_agent_statements": []` (example 8) |
| `gossip-1.2-no-key.json` | the same for `carol-api`, for which no key entry is remembered: both lists empty (example 8) |

`mesh-1.2-example.json` goes with `tailnet-with-pings.json` above: alice and frank have the same
addresses in both. `expires_at` in them is 14:05:00 UTC on 2026-12-23, so a test holds it against
a clock of its own.

What is in them that the requirements do not give: frank's counts in the ledger (`last_ok_age_s`,
`fails`, `sent`, `recv`, `bytes_out`, `bytes_in`, `lag`) and the two long strings of bob-docs's
key entry are made up. Every public key and signature is cut short and ends in `…`, as the
requirements cut them, so none is the length a real one has, and none verifies.

The four are of `proto` 3, and say nothing of whether a key was removed. The viewer reads them
as before: a row of `lead_agents` without `public_key_hash` is of a key.

## A removed key: what agent-grange said release 1.3.0 answers

In release 1.3.0 a group's super user can remove a lead agent's key (R4.23), and `proto` is 4.
These two were written on 2026-12-26 from what the agent-grange session said its routes
answer after a removal, while that revision of the requirements was being written and before
it was built. No grange has given them. When the requirements have examples of their own, or a
real 1.3.0 grange has answered, those take their place.

| file | what it is |
|---|---|
| `mesh-1.3-key-removed.json` | `mesh-1.2-example.json` with `proto` 4 and its `lead_agents` replaced by the two rows that were given: `alice-web`, which has a key and so a `public_key_hash`, and `bob-docs`, whose key was removed: null for the hash, the removal's serial, `statement_serial` 0, and null for `expires_at` and `agents` |
| `gossip-1.3-key-removed.json` | `gossip-1.2-key-and-no-statement.json` with `proto` 4 and what was given for `bob-docs` once removed: the digest lists him as `[2, 0]`, and his key entry is the removal, with null for `public_key` |

What is in them that was not given: everything that comes from the 1.2.0 examples they are made
from. The hash of `alice-web`'s key is cut short as it was given, and ends in `…`; her
`expires_at` is the time given, which is in December 2025, so a test that reads it does not
hold it against a clock. The removal's signature is the made-up one of the example it replaces.

The answers of `GET /v1/mesh` and `GET /v1/mesh/gossip` that real granges gave before 1.2.0 were
kept here until the viewer stopped reading that shape. They are in this repository's history
(release 0.1.10).
