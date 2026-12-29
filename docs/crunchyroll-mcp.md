# Crunchyroll thin MCP (unofficial API)

[Magyarul](crunchyroll-mcp.hu.md)

`snitt_crunchyroll` / `snitt-crunchyroll-mcp` setup. **There is no official public API**; this is a personal, best-effort tool with ToS and breakage risk.

## Decisions

- Own thin MCP (modelled on the AniDB one), not the npm `@striderlabs/mcp-crunchyroll`.
- Writes go **only to Crunchyroll**. The Google Sheet is the **source**; the rating comes from its **computed 5★** column (`1s`…`5s`).
- Auth: local token file (`etp_rt` → refresh), no password in chat or `mcp.json`.
- Finished series → **series-level** watched only; in progress → episode / playhead.

Detailed plan: Project store `internal/crunchyroll-mcp-plan.md`.

## Auth (token file)

1. Sign in to Crunchyroll in the browser.
2. DevTools → Application/Storage → Cookies → copy the value of **`etp_rt`** (not into chat).
3. Locally:

```bash
cd /home/balage/devel-magan/snitt-mcp
source .venv/bin/activate
pip install -e ".[all]"
snitt-crunchyroll login-etp-rt
# getpass asks for etp_rt → ~/.config/snitt/crunchyroll.json (0600)
snitt-crunchyroll session-status
```

Optional bootstrap env (temporary): `CRUNCHYROLL_ETP_RT` — do not commit it. Token path override: `CRUNCHYROLL_TOKEN_FILE`.

Logout: `snitt-crunchyroll logout` or MCP `crunchyroll_logout`.

### Cloudflare / 403 "Just a moment..."

Auth on `www.crunchyroll.com` often gives automated clients a CF challenge. The client uses **`beta-api.crunchyroll.com`**. The auth body always sends the `device_id` / `device_type` fields (without them: HTTP 400 `missing_required_field`). Primary grant: `etp_rt_cookie`. On 403/CF: use a fresh cookie, no VPN, and try again later.

## Cursor `mcp.json`

No secret in env — it comes from the token file:

```json
"snitt-crunchyroll": {
  "command": "/home/balage/devel-magan/snitt-mcp/.venv/bin/snitt-crunchyroll-mcp",
  "args": []
}
```

After an MCP reload: `crunchyroll_session_status`, then plan_* → allow_save writes.

## MCP tools

| Tool | Role |
|------|--------|
| `crunchyroll_session_status` | local token status |
| `crunchyroll_search` | search |
| `crunchyroll_get_series` / `crunchyroll_get_seasons` / `crunchyroll_get_episodes` | catalog |
| `crunchyroll_get_watchlist` | read the watchlist |
| `crunchyroll_plan_watchlist_add` → `crunchyroll_watchlist_add` | add to the watchlist (gated) |
| `crunchyroll_plan_watchlist_remove` → `crunchyroll_watchlist_remove` | remove from the watchlist (gated) |
| `crunchyroll_get_custom_lists` / `crunchyroll_get_custom_list_items` | own lists |
| `crunchyroll_plan_custom_list_create` → `crunchyroll_custom_list_create` | create a list (gated) |
| `crunchyroll_plan_custom_list_add_item` → `crunchyroll_custom_list_add_item` | add an item to a list (gated) |
| `crunchyroll_plan_custom_list_remove_item` → `crunchyroll_custom_list_remove_item` | remove an item (gated) |
| `crunchyroll_plan_mark_watched` → `crunchyroll_mark_watched` | watched (gated) |
| `crunchyroll_plan_set_playhead` → `crunchyroll_set_playhead` | in progress (gated) |
| `crunchyroll_plan_rate_series` → `crunchyroll_rate_series` | 1–5★ (gated; source is the sheet's 5★) |
| `crunchyroll_logout` | delete the token file |

## Agent workflow (sheet → CR)

1. `snitt-sheets` — read the row's **computed 5★** value (not the raw score out of 10).
2. `crunchyroll_search` / resolve the id.
3. Finished series: `plan_mark_watched(level=series)` → `mark_watched(allow_save=true)`.
4. Rating: `plan_rate_series(stars=<sheet 5★>)` → `rate_series(allow_save=true)`.
5. In progress: episode mark and/or playhead — do not mark the series as finished.

Live AUTH and writes only after an explicit OK; unit tests use mock HTTP.
