# Jarvis Dashboard API (v6.0)

Server: `python server.py [--port 8765] [--no-engine]`, binds to `127.0.0.1` only.
Token is printed at startup and stored in `data/.dashboard_token` (or `JARVIS_TOKEN` env, min 16 chars).

## Auth
- REST: `Authorization: Bearer <token>` on every `/api/*` route except `/api/health`.
- WebSocket `/ws`: first message must be `{"type":"auth","token":"..."}` within 5s.
- Browser `Origin` must be in the allowlist (default `http://localhost:5173`, `:4173`; override with `JARVIS_ALLOWED_ORIGINS`, comma separated). Host header must be localhost/127.0.0.1.

## REST
| Method | Path | Purpose |
|---|---|---|
| GET | /api/health | liveness (no auth) |
| GET | /api/state | state, muted, engine status |
| GET | /api/events?after=seq&limit=n | event history |
| GET | /api/system | cpu/ram/disk/battery/net |
| GET/POST | /api/tasks | list / add |
| POST | /api/tasks/{id}/done | mark done |
| DELETE | /api/tasks/{id} | delete |
| GET/POST | /api/notes | list / add |
| DELETE | /api/notes/{index} | delete |
| GET/POST | /api/memory | list / add |
| DELETE | /api/memory/{index} | delete |
| GET/POST | /api/applications | list / add |
| PATCH/DELETE | /api/applications/{id} | update / delete |
| GET | /api/documents | list files in documents/ |
| POST | /api/documents/open | open one file (basename only) |
| GET/PATCH | /api/settings | read / change (tts_backend, groq_voice, emotion_tags, speak_max_chars) |
| POST | /api/command | send a command |

## Commands
`text` (with `text`), `listen`, `end_conversation`, `mute`, `unmute`, `stop_speaking`.

## WebSocket events (server -> client)
Every event: `{seq, ts, type, ...}`.
`snapshot` (on connect), `state` (idle|listening|thinking|speaking|muted), `transcript`, `reply`,
`tool` (phase start|end, call_id, name, args, ms, result), `level` (mic|voice, not stored),
`speech`, `notice`, `error`, `engine`, `wake`, `system`, `ack`, `ping`.

Client -> server: `{"type":"command","command":{...}}` -> `ack`.

