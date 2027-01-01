# AniDB thin MCP + UDP client

[Magyarul](anidb-mcp.hu.md)

Setup and license choice for `snitt_anidb` / `snitt-anidb-mcp`.

## License / library choice

**Decision: own minimal UDP wrapper (MIT-compatible with this repo), not PyPI `anidb-client`.**

| Option | Notes |
|--------|--------|
| **`anidb-client` (PyPI)** | Mature, rate-limit aware, mylist helpers. **GPL-3.0-or-later**; Python **≥ 3.14.5**; pulls `pycryptodome` + `sqlalchemy`. Local `.venv` is 3.14.x so the version floor is fine, but **GPL cannot be bundled into the main package without Balázs’s explicit approval**. |
| **Owned `snitt_anidb` (chosen)** | Thin stdlib UDP + hard flood limiter + ban latch + gated `MYLISTADD`. No GPL dependency. Fits shared-lib + thin MCP pattern. |

If Balázs later approves GPL, wrapping `anidb-client` behind the same MCP surface remains possible; do not vendor its sources into this tree without that approval.

## AniDB client registration (required)

UDP `AUTH` needs a **registered** `client` / `clientver`:

1. Read [UDP API Definition](https://wiki.anidb.net/UDP_API_Definition) (protover **3**).
2. Register a new client name via the links on that page (“register it here and here”) / [UDP Clients](https://wiki.anidb.net/UDP_Clients) pointer (do **not** reuse another app’s name).
3. Name rules: lowercase `a-z` only, length **4–16** (e.g. `snittanidb`).
4. Start `clientver` at `1`; bump on each release that changes protocol behaviour.

Website password is used for AUTH. Profile “API password” is only for optional ENCRYPT — unused here.

## Credentials (password sources)

**Never put the website password in `mcp.json` or git.** Prefer wallet or a local `0600` file over env/cfg.

Non-secret identity (ENV or `~/.config/snitt/anidb.cfg`):

- `ANIDB_USER`
- `ANIDB_CLIENT` — registered client name
- `ANIDB_CLIENTVER` — integer
- `ANIDB_PROTOVER` — optional, default `3`
- `ANIDB_CONFIG_FILE` — optional identity-config path override
- `ANIDB_PASS_FILE` — optional override for the password file (default `~/.config/snitt/anidb.pass`)

### Password resolution order (AUTH / hydrate)

1. **Process memory** — MCP tool `anidb_set_password` (result `{ok, ready}` only; never echoed/logged) or a previous resolve in this process.
2. **Secret Service / KWallet** — `secret-tool` first (libsecret), then optional `kwallet-query` fallback.
3. **Local file** — `~/.config/snitt/anidb.pass` (plain text, **mode `0600`** required; rejected if group/other bits are set). On Windows the file's ACL is checked instead: only you, SYSTEM and Administrators may have access. Not the identity `anidb.cfg`.
4. **`getpass`** — interactive CLI only (`AniDBClient(interactive=True)` / `snitt-anidb session-status`).
5. **Deprecated last resort:** `ANIDB_PASS` or cfg `pass`/`password` — still read, but do not use for new setups.

Clear memory + session with `anidb_clear_credentials` (best-effort UDP `LOGOUT`). Restarting the MCP process clears memory; wallet/file still apply on the next AUTH.

If nothing is available (non-interactive), AUTH fails with a message that points at `anidb_set_password` / `secret-tool` / `anidb.pass`.

### Locked wallet

Before a wallet lookup the client reads the default Secret Service collection's `Locked` D-Bus property (`busctl`, else `gdbus`). This never opens an unlock prompt. On KDE Plasma 6 that collection is the KWallet `kdewallet` (served by `ksecretd`).

- **Locked:** the `secret-tool` / `kwallet-query` lookups are skipped, because they would open an unlock prompt and block until the 5 s timeout. The pass file and deprecated env/cfg password still apply.
- **No password from anywhere else:** AUTH tools return `ok: false` with `code: "wallet_locked"`, `error_type: "AniDBWalletLockedError"`, an `action` text for the agent (ask the user to unlock, retry once, no retry loop) and an `unlock_command`:

  ```bash
  secret-tool lookup service snitt-anidb username YOUR_USER >/dev/null
  ```

  Run in a terminal, it shows the unlock prompt and prints nothing.
- **Status:** `anidb_session_status` reports `wallet: "locked" | "unlocked" | "unavailable"` (no UDP, no prompt).
- **CLI:** `snitt-anidb session-status` prints the same JSON and exits with **3** instead of asking with `getpass`.

Once the password is loaded it stays in process memory, so locking the wallet later does not affect a running MCP server.

Some MCP hosts (e.g. the Claude desktop app) start servers with a minimal environment, without `DBUS_SESSION_BUS_ADDRESS` / `XDG_RUNTIME_DIR`. The wallet helpers then get the standard per-user bus `/run/user/<uid>/bus` when that socket exists and belongs to the user; otherwise the wallet shows as `unavailable`.

### Store with `secret-tool` (recommended on KDE/Manjaro)

```bash
# prompts once; stores in the desktop keyring (Secret Service → often KWallet)
secret-tool store --label='AniDB (snitt)' service snitt-anidb username YOUR_USER
```

Lookup attributes used by the client: `service=snitt-anidb`, `username=<ANIDB_USER>`.

Optional native KWallet entry if Secret Service is empty: wallet `kdewallet`, folder `Passwords`, entry `snitt-anidb/<username>` (`kwallet-query`).

### Local password file

```bash
install -m 600 /dev/null ~/.config/snitt/anidb.pass
# put the website password alone on one line (no quotes); never commit this file
```

On Windows (PowerShell); a file in your user folder normally has the right permissions already:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.config\snitt"
notepad "$env:USERPROFILE\.config\snitt\anidb.pass"
```

Identity cfg (no password):

```ini
# ~/.config/snitt/anidb.cfg
user=YOUR_USER
client=snittanidb
clientver=1
# protover=3
# pass=  # deprecated — prefer secret-tool / anidb.pass / anidb_set_password
```

## Flood rules / ban latch

Client enforces wiki flood protection:

- After the first packets: **≥ 2 s** between datagrams
- Sustained (≥ 5 packets since idle reset): **≥ 4 s**
- **One** shared session/socket per MCP process
- On `504` / `555`, ACCESS DENIED, timeout, or unparseable reply → **ban latch** stops all further calls until `anidb_reset_ban_latch` (local clear only)

Do not retry blindly after a ban (dropped packets still count toward rate).

## Install

```bash
cd /home/balage/devel-magan/snitt-mcp   # space-free symlink
source .venv/bin/activate
pip install -e ".[all]"   # includes mcp; anidb is stdlib
```

Entry points: `snitt-anidb-mcp` (stdio MCP), `snitt-anidb` (CLI helpers).

## Cursor `mcp.json` snippet

Never put `ANIDB_PASS` in `mcp.json`. Prefer wallet/`anidb.pass`, or call `anidb_set_password` after the server starts:

```json
"snitt-anidb": {
  "command": "/home/balage/devel-magan/snitt-mcp/.venv/bin/snitt-anidb-mcp",
  "args": [],
  "env": {
    "ANIDB_USER": "PASTE_LOCAL_ONLY",
    "ANIDB_CLIENT": "snittanidb",
    "ANIDB_CLIENTVER": "1"
  }
}
```

Or omit `env` and use `~/.config/snitt/anidb.cfg` (still omit `pass`).

### How Balázs uses it in Cursor chat

1. Ensure `mcp.json` has user/client/clientver only (no password).
2. One-time: `secret-tool store … service snitt-anidb username …` **or** `~/.config/snitt/anidb.pass` mode `0600` **or** plan to call `anidb_set_password` each MCP restart.
3. Reload MCP / restart the `snitt-anidb` server.
4. If using memory-only: ask the agent to call `anidb_set_password` (expect `{ "ok": true, "ready": true }` — password must not appear in the result). Wallet/file hydrate automatically on AUTH.
5. Then use `anidb_session_status` / lookup / mylist tools (session stays in that MCP process).
6. Optional: `anidb_clear_credentials` clears memory password + session (does not delete wallet/file).

## MCP tools

| Tool | Role |
|------|------|
| `anidb_session_status` | Local status (no UDP) |
| `anidb_set_password` | Store password in process memory (`ok`/`ready` only) |
| `anidb_clear_credentials` | Clear memory password + session |
| `anidb_lookup_anime` | `ANIME` by `aid` or exact `aname` |
| `anidb_lookup_episode` | Single `EPISODE` by `eid` or `aid`+`epno` (+ `snitt_fields` mapping); not a season dump |
| `anidb_mylist_get` | Bounded `MYLIST` |
| `anidb_mylist_stats` | `MYLISTSTATS` |
| `anidb_plan_mark_watched` | Dry-run `MYLISTADD` preview |
| `anidb_mark_watched` | Gated write (`allow_save=true`) |
| `anidb_plan_set_watched_date` | Dry-run `MYLISTADD` edit preview for watched date |
| `anidb_set_watched_date` | Gated `MYLISTADD` edit (`allow_save=true`) |
| `anidb_plan_vote` | Dry-run `VOTE` preview (UI 1–10 → `value=stars*100`; default permanent) |
| `anidb_vote` | Gated `VOTE` (`allow_save=true`; `temporary=true` for Temporary Vote) |
| `anidb_reset_ban_latch` | Clear local ban latch |

### Watched date (`viewdate`)

AniDB mylist UI: **Watched Yes** + date field only (`dd.mm.yyyy` hint; no time). UDP (wiki `MYLISTADD` optional params):

- `edit=1`
- `viewed=1` (required so `viewdate` is not disregarded)
- `viewdate={int4}` — unix seconds
- Prefer `lid=…&edit=1` (less server load); else `aid` + `generic=1` + `epno`

Tool input is **date-only**: `YYYY-MM-DD` or UI `dd.mm.yyyy`. Mapped to `viewdate` at **00:00:00 UTC** (no time component). `state` / other optionals are omitted on edit so existing values stay (wiki: unsupplied optionals unchanged).

Permanent Vote maps to UDP `VOTE type=1&id={aid}&value={stars*100}`. AniDB rejects permanent votes until finished airing (`363 PERMVOTE NOT ALLOWED`); use Temporary Vote in that case.

Fuzzy search is **not** implemented (UDP has no safe fuzzy search without flooding; use exact name or aid).

Full episode lists: do **not** loop `anidb_lookup_episode` for a whole season (flood/ban risk). Prefer npm **`mal-mcp`** `get_anime_episodes`, then `snitt_client.episode_titles` helpers / `snitt_plan_update_episode`.

## Live traffic policy

Offline unit tests use `MockUdpTransport` only. Agents must **not** send authenticated UDP unless Balázs supplies credentials **and** explicitly allows the first live call.
