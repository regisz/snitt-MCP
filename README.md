# snitt-client

[Magyarul, röviden](README.hu.md)

Shared Python library + thin CLI + local stdio MCP for verified Snitt.hu sheet fetch / dry-run / gated save.

Endpoints and field names come from Project mapping captures only (no invented APIs).

## Setup

```bash
cd /home/balage/devel-magan/snitt-mcp
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,mcp]"
# Google Sheets helper (gspread) as well:
pip install -e ".[sheets]"
# or everything: pip install -e ".[all]"
```

Packages under `src/`:

- `snitt_client` — Snitt HTTP/CLI/MCP, and `snitt-agent-mcp` for an unattended agent (see `docs/agent-mcp.md`)
- `snitt_google_sheets` — thin `gspread` wrapper (optional extra)
- `snitt_anidb` — AniDB UDP client + `snitt-anidb-mcp` (stdlib; see `docs/anidb-mcp.md`)
- `snitt_crunchyroll` — unofficial Crunchyroll client + `snitt-crunchyroll-mcp` (token file; see `docs/crunchyroll-mcp.md`)

**Snitt auth** (cookie/session — **not** browser OAuth; never paste into chat):

- env `SNITT_COOKIE`, or
- first line of `~/.snitt-hu-downloader.cfg`

**Google Sheets auth** (browser OAuth preferred; never paste into chat) — see `docs/google-sheets-oauth.md`:

1. Desktop OAuth client JSON → `~/.config/snitt/google-oauth-client.json`
2. First run: `snitt-sheets-auth` (opens browser, stores refresh token at `~/.config/snitt/google-oauth-token.json`)
3. Optional fallback: service-account JSON via `GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE` / `~/.config/snitt/google-service-account.json`

## Dry-run examples

```bash
# parse sheet (live GET; read-only)
snitt fetch --slug nyarido-szamitas

# dry-run műfaj plan (live GET + genres API; no POST)
snitt plan-genre --slug nyarido-szamitas --name thriller

# dry-run open tag plan
snitt plan-tag --slug grancrest-senki --name politika
snitt list-warnings --slug nyarido-szamitas
snitt plan-warning --slug grancrest-senki --name erőszak

# dry-run description plan (no POST)
snitt plan-description --slug dota-a-sarkany-vere --text "példa szöveg"

# dry-run new sheet plan (no POST)
snitt plan-create --kind anime --mal-id 5114
snitt plan-create --kind asian --mdl-id 713669-the-goblin
# apply-create without --allow-save refuses and does not POST
snitt apply-create --kind anime --mal-id 5114

# dry-run full create / repair (no POST). Links only when the source gives the URL:
# MAL, AniDB, AniList, Crunchyroll if available, Wikipedia, official site,
# IMDb. Do not invent URLs. Same rule for repair.
snitt plan-full-create --kind anime --mal-id 55651
snitt plan-repair --slug tonikaku-kawaii-joshikou-hen-2023 --mal-id 55651
# repair only the named steps; --imdb-id takes the id found on IMDb when MAL gives none
snitt plan-repair --slug tonikaku-kawaii-sns-2021 --imdb-id tt15296306 --only imdb_id --only links
# original premiere: from MAL, or --premiere with the date found on AniDB
snitt plan-repair --slug suisei-no-gargantia --premiere 2013-04-07 --only premiere
# apply without --allow-save refuses; episode create stays refused until a Mentés sample exists
snitt apply-full-create --kind anime --mal-id 55651
snitt apply-repair --slug tonikaku-kawaii-joshikou-hen-2023 --mal-id 55651

# dry-run poster plan (GET form; no download, no upload); with only --mal-id the large MAL image is chosen
snitt plan-poster --slug tonikaku-kawaii-joshikou-hen-2023 --mal-id 55651
# apply-poster without --allow-save refuses and does not upload
snitt apply-poster --slug tonikaku-kawaii-joshikou-hen-2023 --image-file ./poster.jpg
# with --allow-save it downloads an https URL (or the large MAL image of --mal-id), uploads it, and deletes the temporary file
snitt apply-poster --slug tonikaku-kawaii-joshikou-hen-2023 --mal-id 55651
snitt list-descriptions --slug nyarido-szamitas

# streaming + links (GET / dry-run; no POST)
snitt list-streaming --slug nyarido-szamitas
snitt plan-streaming --slug nyarido-szamitas --service-name Netflix
snitt list-links --slug nyarido-szamitas
snitt plan-link --slug nyarido-szamitas --url "https://example.com/lawful"
snitt list-posters --slug nyarido-szamitas
snitt list-trailers --slug nyarido-szamitas
snitt plan-trailer --slug nyarido-szamitas --url "https://www.youtube.com/watch?v=8Eg-BaDX85s" --voice japán --subtitle angol
snitt plan-delete-trailer --slug nyarido-szamitas --trailer-id 38705

# crew / cast / artist reads (GET only; no POST)
snitt list-crew --slug nyarido-szamitas
snitt list-cast --slug nyarido-szamitas
snitt fetch-contribution --id 1063350
snitt fetch-artist --slug hanae-natsuki
snitt search-artists --q "Hanae Natsuki"
snitt list-episodes --slug nyarido-szamitas

# crew / cast write dry-run (GET form only; crew apply POSTs only with --allow-save)
snitt plan-add-crew --slug nyarido-szamitas --name "Example Name" --job rendező
snitt apply-add-crew --slug nyarido-szamitas --name "Example Name" --job rendező
snitt plan-delete-crew --slug nyarido-szamitas --contribution-id 1063340
snitt apply-delete-crew --slug nyarido-szamitas --contribution-id 1063340
snitt plan-add-cast --slug nyarido-szamitas --name "Example Actor" --role "szerep (hang)"
snitt plan-set-cast-voices --id 1063350 --voice "Example Voice"
snitt plan-set-main-cast --slug nyarido-szamitas --id 1063350
snitt plan-set-cast-episodes --id 1063350 --pattern s01

# user-actions (GET / dry-run only; no POST)
snitt fetch-watching-form --slug grancrest-senki
snitt plan-mark-watched --slug grancrest-senki --episode-label "1x01"
snitt plan-favorite --slug grancrest-senki --want-favorite true
snitt plan-set-rating --slug grancrest-senki --stars 8
snitt plan-add-review --slug grancrest-senki --text "példa vélemény"
snitt plan-delete-watching --watching-id 12345
snitt plan-delete-review --review-id 2317943
```

Writes are refused unless `--allow-save` is passed (and Balázs explicitly allowed the change):

```bash
# will refuse without --allow-save
snitt apply-genre --slug nyarido-szamitas --name thriller
snitt apply-mark-watched --slug grancrest-senki --episode-label "1x01"
```

## Cursor MCP (local stdio)

1. Install with MCP extras: `pip install -e ".[mcp]"`
2. Ensure session via `SNITT_COOKIE` or `~/.snitt-hu-downloader.cfg` (not in chat / not in git).
3. Use the canonical repo path (no spaces) in `command`, e.g. `docs/cursor-mcp.json.example`
   in `~/.cursor/mcp.json` (or project `.cursor/mcp.json`). A compatibility symlink may exist at
   `~/devel-magán/snitt.hu - MCP` → `devel-magan/snitt-mcp`; do not point MCP `command` at the old name.

```json
{
  "mcpServers": {
    "snitt": {
      "command": "/home/balage/devel-magan/snitt-mcp/.venv/bin/snitt-mcp",
      "args": [],
      "env": {
        "SNITT_MCP_CATALOG_REV": "64"
      }
    },
    "snitt-sheets": {
      "command": "/home/balage/devel-magan/snitt-mcp/.venv/bin/snitt-sheets-mcp",
      "args": []
    },
    "snitt-anidb": {
      "command": "/home/balage/devel-magan/snitt-mcp/.venv/bin/snitt-anidb-mcp",
      "args": [],
      "env": {
        "ANIDB_USER": "PASTE_LOCAL_ONLY",
        "ANIDB_CLIENT": "snittanidb",
        "ANIDB_CLIENTVER": "1"
      }
    },
    "snitt-crunchyroll": {
      "command": "/home/balage/devel-magan/snitt-mcp/.venv/bin/snitt-crunchyroll-mcp",
      "args": []
    }
  }
}
```

Install MCP extras first: `pip install -e ".[all]"` (mcp + gspread; AniDB is stdlib).

Alternative without symlink: `bash -lc` wrapper — see `docs/cursor-mcp-bash-wrapper.json.example`.

Optional: `SNITT_COOKIE` / `GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE` / AniDB ENV under each server's `env`.

4. Reload MCP / restart Cursor; tools under `snitt`, `snitt-sheets`, `snitt-anidb`, and `snitt-crunchyroll`.

When tools are added, tool annotations change, or initialize instructions or tool descriptions change, bump local `mcp.json` `snitt.env.SNITT_MCP_CATALOG_REV` (example uses `64` because of the donghua sources) so Cursor invalidates a stale `tools/list` fingerprint — Reload alone may not rediscover.

## MCP for an unattended agent (home server)

`snitt-agent-mcp` serves the tools on 127.0.0.1 with a key. Every save waits until Balázs approves the exact request in a separate Telegram bot. Setup and
access control: `docs/agent-mcp.md`. The version for cloud chats (HTTPS, OAuth, no saves) is on the `snitt-public-remote` branch.

A read tool that opens a new Snitt page needs that page in `SNITT_PATH_RE` (`agent_server.py`). A new save needs its address in `WRITE_PATHS`
(`save_approval.py`).

## Agent files

`AGENTS.md` holds the general rules for every agent (Grok, Cursor, Claude Code). `CLAUDE.md` only imports it, so edit `AGENTS.md`.

Two skills are in `.claude/skills/`, where Claude Code, Cursor, and Grok Build look for them. Do not add copies elsewhere.

- `snitt-adatlap`: tag rules, which crew to add, and Balázs's decisions.
- `snitt-adatlap-javitas`: the step-by-step repair of a sheet, with a self-check at the end. The file is
  `src/snitt_client/data/skills/snitt-adatlap-javitas/SKILL.md`, inside the package, so the home server has it too. The file in `.claude/skills/` only points to it
  (not a symlink, because Git on Windows does not create one by default); its header must match, and a test checks that.
  Other clients get the same text from the `snitt_guide` tool and the `snitt-adatlap-javitas` prompt (argument: `url`).

## Sheet rules

The initialize instructions are short and point to `snitt_guide`. The tool descriptions tell other chats these rules:

- Anime sheet data comes from MAL; show the IMDb link when one exists.
- The help line do not use IMDb is for Asian live-action sheets sourced from MyDramaList, DramaWiki, and AsianWiki, not for that anime IMDb link.
- Anime Gyártó is the MAL studios list. Any other sheet uses IMDb Production Companies. Do not copy MAL producers or OMDb Production. If the chosen source cannot be read, leave Gyártó empty and say so.
- IMDb Company Credits URL: take the title IMDb URL and append `companycredits/?ref_=tt_dt_cmpy#production`. The fragment is not sent; request `https://www.imdb.com/title/<id>/companycredits/?ref_=tt_dt_cmpy`. If that GET returns a challenge or an unreadable page, open the same URL in a background browser and read only the Production Companies names. If the browser shows a challenge or captcha, stop, leave Gyártó empty, and say so. Do not solve a captcha, bypass a challenge, or use a hidden API.
- Series duration stays empty: Snitt has no episode-length field. Fill duration only when the sheet is not a series.
- A filled field missing from form.edit_book is locked and can change only by hibabejelentés. Repair reports that field as locked and does not treat the missing form field as a hard error. Repair does not submit hibajavitas. An empty field still on the form can still be planned.
- Apply-repair POSTs the sampled form.edit_book Mentés only when allow_save is true, and only for fields still present on the form. Locked fields absent from the form are not posted. Repair does not submit hibajavitas.
- An empty original premiere (Eredeti bemutató) is planned from the MAL Aired start date. It stays empty when the sheet's year, episode 1, or a second MAL link speaks against that date; then look it up on AniDB and pass `premiere`. The date locks after the save, and the repair re-reads it from the sheet.
- Snitt has two edit forms. `/filmek/<slug>/setup` has only the empty fields. `/filmek/<slug>` is the full form of a sheet that you may still edit; there a script fills in műfaj, nemzetiség, and figyelmeztetés, so the repair sends their stored ids back, refuses to save when it cannot read them, and compares every field after the save. Episodes have the same two forms.
- An episode's Eredeti cím is checked before the save. On an Asian sheet (by its genres and nationalities, such as `anime`, `japán`, `koreai`, `kínai`) it is `<original script> (<transcription>)`, such as `鑑定士は不遇職 (Kanteishi wa Fuguushoku)`; an original title in Latin letters stands alone. On any other sheet the help asks for the transcription only beside a Hungarian title, in the same order; the save accepts the title without it. The tag `Japán` (set in Japan) does not count. `asian` overrides the sheet.
- A comma inside a Gyártó name is sent as `\,`, because Snitt splits the list at commas. The save is refused when the full form shows other names than the sheet.
- Angol cím of an Asian work lists every English title. MAL Synonyms and MyDramaList Also Known As mix languages, so the plan only shows them; pass the English ones as `english_titles` (`--english-title`).
- An anime or other Asian sheet is not created without a full premiere date (year, month, day).
- Full-create is create, then the same repair.
- Add links only when the source gives the URL: MAL, AniDB, AniList, Crunchyroll if available, Wikipedia, official site, IMDb. Other services in the MAL Streaming Platforms box are not added automatically, because MAL does not say whether the title is available in Hungary. The plan lists them in skipped_streaming_links. Add one with snitt_apply_link when the title is surely available there in Hungary and the URL is its own page, not the service's home page.
- A series gets the sorozat genre.
- Follow https://snitt.hu/sugo/filmadatlap, https://snitt.hu/sugo/cimkek, https://snitt.hu/sugo/alapok, and https://snitt.hu/sugo/hibak-az-oldalon.
- Artist pages https://snitt.hu/sugo/filmadatlap-muveszek and https://snitt.hu/sugo/muveszek: read tools list crew and cast and fetch artist pages; artist writes are later work. Anime cast order source is Anime News Network, and only for order.
- Cast commands are query, create, edit while a field is still on the live form, and delete. Anime cast data comes from MAL. For a Chinese anime (donghua) cast and crew also come from Bangumi (bangumi.tv, among the external links of the MAL page) and AniList; say that there is no source only when all three are empty. Before adding a person, read how Snitt already stores that name. Stored Snitt order wins. A new artist is family name first, with no comma. A requested edit field missing from the live form is not editable, not a command error. Edit and delete read the cast-row Menü gear form. Delete is planned only when that form shows Törlés. Apply-add-cast POSTs the sampled Hozzáadás only when allow_save is true, and only the sampled fields. Apply refuses without allow_save. Apply-edit-cast POSTs only a role change (on another user's row only an empty role can be filled in), apply-delete-cast POSTs the sampled Törlés, and both need allow_save. Do not submit hibajavitas.
- Crew job must be one of these form values: alkotó, rendező, forgatókönyvíró, író, operatőr, zeneszerző, executive producer, producer, gyártásvezető, vágó, hangmérnök, hang, karaktertervező, főanimátor, animátor, díszlettervező, jelmeztervező, látványtervező, speciális effektusok, vizuális effektusok, művészeti rendező, sminkes, fodrász, kaszkadőr, szerkesztő, koreográfus, feliratozó (némafilm), casting.
- Unambiguous MAL mappings: Director → rendező; Original Creator → alkotó; Music → zeneszerző; Character Design → karaktertervező; Producer → producer; Editing → vágó; Director of Photography → operatőr; Special Effects → speciális effektusok; Key Animation → animátor; In-Between Animation → animátor; Animation Director → főanimátor; Chief Animation Director → főanimátor.
- 2nd Key Animation → animátor only when treated as animation drawing; if unsure, skip.
- Skip a MAL role that maps to more than one job or to none, including Script, Series Composition, Sound Director, Art Director, Assistant Producer, Associate Producer, Planning, Background Art, Color Design, Sound Effects, Storyboard, Episode Director, and theme-song roles.
- Snitt stored name order wins. When the artist is new, use family name first without a comma.
- Before a person is added, the name is searched, and when nobody has exactly that name, the surname too. If the surname is on Snitt, nothing is saved without `confirm_new_artist=true`. Two artist pages with the same name are always refused, and so is a save when the search fails.
- Add one person and one job at a time. If one person has two unambiguous jobs, add both rows. Do not re-add a person already on the sheet for the same job.
- Crew delete uses the sampled Törlés control: POST /kozremukodesek/<id> with body _method=delete, XHR headers, and X-CSRF-Token from the page. The browser confirm text is Biztosan törlöd? Refuse without allow_save. With allow_save, delete only that contribution id, then re-fetch the sheet crew list. Do not store or log cookies or the token.
- Tag lookup reads the saved catalog, including warning tags. The catalog comes from https://snitt.hu/cimkek/osszes and https://snitt.hu/cimkek/figyelmezteto. The usage note is the text shown on the tag page; a tag with no note stays empty. When a plain and a warning tag share a name, lookup by name and tag add use the plain tag; the tag list shows both. Warning tags have their own tools: `snitt_list_warnings`, `snitt_plan_add_warning`, `snitt_apply_warning`. The sheet page does not list them; they are at `/filmek/<slug>/warnings`. Catalog file: `src/snitt_client/data/snitt-tag-catalog.json`.

### Tool names

| Tool | Role |
|------|------|
| `snitt_guide` | the repair workflow and rules (SKILL.md), whole or one `section`; call it before editing a sheet |
| `snitt_fetch_sheet` | GET + parse sheet, with `basic_data`: titles, years, premieres, length, age rating, producers (Gyártó), IMDb id |
| `snitt_resolve_tag` | saved catalog tag, including warning tag and usage note |
| `snitt_resolve_genre` | műfaj id from API |
| `snitt_list_tags` | saved catalog tags matching `q`, including warning tags |
| `snitt_list_genres` | műfaj autocomplete list (`q` required; empty → 403) |
| `snitt_plan_add_tag` | dry-run open tag |
| `snitt_plan_add_genre` | dry-run műfaj |
| `snitt_plan_add_description` | dry-run description |
| `snitt_apply_tag` | gated POST (`allow_save=true`) |
| `snitt_list_warnings` | warning tags of a sheet (GET `/filmek/<slug>/warnings`) |
| `snitt_plan_add_warning` | dry-run warning tag |
| `snitt_apply_warning` | gated POST (`allow_save=true`); verified on the warning list |
| `snitt_apply_genre` | gated POST (`allow_save=true`) |
| `snitt_apply_description` | gated POST (`allow_save=true`) |
| `snitt_list_descriptions` | GET `/filmek/<slug>/leirasok` list |
| `snitt_list_links` | GET `/filmek/<slug>/linkek` list |
| `snitt_list_streaming` | szerkesztés Streaming catalog + sheet |
| `snitt_plan_add_link` | dry-run POST `…/linkek/add` |
| `snitt_apply_link` | gated POST; Mentés title = user/host default (not scrape) |
| `snitt_list_posters` | posters of a sheet: id, full-size image URL, uploader, date, and which one the sheet shows |
| `snitt_list_trailers` | trailers of a sheet: YouTube id, voice and subtitle language |
| `snitt_plan_add_trailer` | dry-run trailer add from a YouTube URL, with Hungarian language names |
| `snitt_apply_trailer` | gated POST (`allow_save=true`); verified on the trailer list |
| `snitt_plan_delete_trailer` | dry-run trailer delete; refused when Snitt shows no Törlés (own trailers only) |
| `snitt_apply_delete_trailer` | gated delete (`allow_save=true`); verified on the trailer list |
| `snitt_plan_update_link` | dry-run PATCH `/linkek/<id>` (own links only) |
| `snitt_apply_update_link` | gated PATCH title/url (`allow_save=true`) |
| `snitt_list_episodes` | GET `/filmek/<slug>/epizodok` list in page order: season, number (`number_text` for `spec` or 7.5), Hungarian/English/original title, air date, and Írta/Rendezte when those cells are present |
| `snitt_list_crew` | GET `/filmek/<slug>` coverbox crew (role, name, artist path, contribution id) |
| `snitt_list_cast` | GET `/filmek/<slug>` Szereplők (actor, role, contribution id, Hungarian voice if present); an empty role means the row has none |
| `snitt_fetch_episode` | GET `/epizodok/<id>/szerkesztes` modal fields |
| `snitt_fetch_contribution` | GET `/kozremukodesek/<id>` role, artist, and film |
| `snitt_fetch_artist` | GET `/muveszek/<slug>` name, nationality, author_data rows |
| `snitt_search_artists` | GET `/kereses?q=` and authors API (`q` required; empty → 403); `surname_matches` when nobody has exactly this name |
| `snitt_plan_add_crew` | dry-run GET new-crew form; known fields; no POST |
| `snitt_apply_add_crew` | POST sampled crew Hozzáadás when `allow_save=true`, then re-fetch crew; a possible new spelling needs `confirm_new_artist=true` |
| `snitt_plan_delete_crew` | dry-run GET crew edit page and sampled Törlés control; no POST |
| `snitt_apply_delete_crew` | POST sampled crew Törlés when `allow_save=true`, then re-fetch crew |
| `snitt_plan_add_cast` | dry-run GET single new-cast form; known fields; no POST |
| `snitt_apply_add_cast` | POST sampled cast Hozzáadás when `allow_save=true`, then re-fetch cast; a possible new spelling needs `confirm_new_artist=true` |
| `snitt_plan_edit_cast` | dry-run GET of the cast-row Menü gear Mentés form; a missing field is not editable |
| `snitt_apply_edit_cast` | POST cast Mentés for a role change on an own row, or to fill in an empty role on another user's row, when `allow_save=true`; then re-fetch cast |
| `snitt_plan_delete_cast` | dry-run GET of the same gear form; reports Törlés when that control is present |
| `snitt_apply_delete_cast` | POST sampled cast Törlés when `allow_save=true`, then re-fetch cast |
| `snitt_apply_add_cast_mass` | refuses while mass `#fields` row names are unknown |
| `snitt_plan_set_cast_voices` | dry-run GET voices form; token encoding unknown; no PATCH |
| `snitt_apply_set_cast_voices` | refuses until a sanitized Mentés sample exists |
| `snitt_plan_set_main_cast` | dry-run GET main-cast `set_main` PATCH href; no PATCH |
| `snitt_apply_set_main_cast` | refuses until a sanitized set_main sample exists |
| `snitt_plan_set_cast_episodes` | dry-run GET `contribution[episodes_pattern]`; no PATCH |
| `snitt_apply_set_cast_episodes` | refuses until a sanitized Mentés sample exists |
| `snitt_plan_update_episode` | dry-run Mentés (titles + air date); refuses an original title in the wrong form |
| `snitt_apply_update_episode` | gated Mentés (`allow_save=true`); `ok` is false when a requested field is locked or another field changed |
| `snitt_plan_add_streaming` | dry-run POST `…/streaming?service=<id>` |
| `snitt_apply_streaming` | gated POST (`allow_save=true`) |
| `snitt_verify_sheet` | re-fetch; optional `expected_tag` |
| `snitt_list_watchings` | filmnézések list (year/type/…) |
| `snitt_series_watch_span` | series first/latest from year pages |
| `snitt_list_ratings` | értékelések: stars + review text |
| `snitt_fetch_rating` | one értékelés detail |
| `snitt_fetch_watching_form` | GET mark-watched modal (episodes / movie fields) |
| `snitt_plan_mark_watched` | dry-run Most néztem… |
| `snitt_apply_mark_watched` | gated POST (`allow_save=true`) |
| `snitt_plan_favorite` | dry-run kedvenc heart add/remove |
| `snitt_apply_favorite` | gated POST (`allow_save=true`) |
| `snitt_plan_set_rating` | dry-run personal 1–10 stars |
| `snitt_apply_set_rating` | gated POST (`allow_save=true`) |
| `snitt_plan_add_review` | dry-run Új értékelés text |
| `snitt_apply_review` | gated POST (`allow_save=true`) |
| `snitt_plan_delete_watching` | dry-run delete one filmnézés |
| `snitt_apply_delete_watching` | gated DELETE (`allow_save=true`) |
| `snitt_plan_delete_review` | dry-run delete one értékelés |
| `snitt_apply_delete_review` | gated DELETE (`allow_save=true`) |
| `snitt_plan_create_sheet` | dry-run new sheet from MAL / MyDramaList / IMDb; sheet rules; no POST |
| `snitt_apply_create_sheet` | gated POST `/filmek` (`allow_save=true`); search refuse; 302 Location verify; sheet rules |
| `snitt_plan_poster` | dry-run poster form GET; `chosen` is the image that apply would use; no download, no upload |
| `snitt_apply_poster` | gated multipart POST (`allow_save=true`) of `image_file`, an https `image_url`, or the large MAL image of `mal_id`; refuse if poster exists; 302 + cover verify |
| `snitt_plan_full_create` | dry-run create, then the same repair plan for the sheet create would produce; sheet rules; no POST |
| `snitt_apply_full_create` | gated create, then the existing repair path (`allow_save=true`); episode create refuses; sheet rules |
| `snitt_plan_repair` | dry-run existing-sheet repair; lists missing source links; optional `imdb_id`, `premiere` and `only`; sheet rules; no new sheet; no POST |
| `snitt_apply_repair` | gated repair (`allow_save=true`); optional `imdb_id`, `premiere` and `only`; never creates a sheet; episode create refuses; sheet rules |

#### `snitt-sheets` server (`snitt-sheets-mcp`)

| Tool | Role |
|------|------|
| `sheets_list_worksheets` | tab titles (id or URL) |
| `sheets_read_records` | all rows as dicts |
| `sheets_append_rows` | gated append (`allow_write=true`) |
| `sheets_update_cells` | gated cell update (`allow_write=true`; inherits neighbour format) |

Typical check: Sheets `sheets_read_records` + Snitt `snitt_list_watchings` / `snitt_series_watch_span`, then compare in chat.

#### `snitt-anidb` server (`snitt-anidb-mcp`)

| Tool | Role |
|------|------|
| `anidb_session_status` | local session / rate-limit / ban (no UDP) |
| `anidb_set_password` | store website password in MCP process memory (`ok`/`ready` only) |
| `anidb_clear_credentials` | clear memory password + session |
| `anidb_lookup_anime` | `ANIME` by aid or exact name |
| `anidb_lookup_episode` | episode of an anime by `aid` and `epno`, or by `eid` |
| `anidb_mylist_get` | bounded `MYLIST` |
| `anidb_mylist_stats` | `MYLISTSTATS` |
| `anidb_plan_mark_watched` | dry-run `MYLISTADD` preview |
| `anidb_mark_watched` | gated write (`allow_save=true`) |
| `anidb_plan_set_watched_date` | dry-run watched-date edit (`viewdate`; date-only) |
| `anidb_set_watched_date` | gated `MYLISTADD` edit (`allow_save=true`; prefer `lid`) |
| `anidb_plan_vote` | dry-run `VOTE` preview (Permanent Vote 1–10 → value×100) |
| `anidb_vote` | gated `VOTE` (`allow_save=true`; `temporary=true` → Temporary Vote) |
| `anidb_reset_ban_latch` | clear local ban latch |

Password: process memory (`anidb_set_password`) → `secret-tool` / KWallet → `~/.config/snitt/anidb.pass` (0600) → getpass (CLI) → deprecated `ANIDB_PASS`. Never put the password in `mcp.json`/git. A locked desktop wallet is reported as `code: "wallet_locked"` with an unlock hint (CLI exit code 3). Full setup: `docs/anidb-mcp.md`.

Writes default to refuse; only pass `allow_save` / `allow_write=true` after explicit Balázs approval.

## Watch history / ratings (read-only)

```bash
# saved catalog tags (non-empty q required) and műfaj autocomplete
snitt list-tags --q harc
snitt resolve-tag --name 3D
snitt list-genres --q thr

# what Balázs watched in 2024 (movies)
snitt list-watchings --year 2024 --type movies

# series start/latest within scanned years (finished_at not on site)
snitt series-watch-span --slug grancrest-senki --years 2025 --type series

# personal stars (+ stars_percent=stars*10) and vélemény text when present
snitt list-ratings --is-reviewed 1
snitt fetch-rating --review-id 2317943
```

Note: `.like_count` percent on detail pages is the **community** average, not Balázs’s score.

## Tests (fixtures only; no live POST)

```bash
pytest -q
```

## Google Sheets (thin gspread layer)

```bash
snitt-sheets-auth          # first-time browser OAuth
snitt-sheets-auth --status # redacted paths only
```

```python
from snitt_google_sheets import GoogleSheetsClient

client = GoogleSheetsClient()  # OAuth token, else service-account fallback
rows = client.read_all_records("<spreadsheet-id-or-url>", "Anime")
```

Direct Sheets API reads (no CSV). Sync Snitt → sheet not wired yet. Full OAuth doc: `docs/google-sheets-oauth.md`.

## Layout

- `src/snitt_client/` — library, CLI, MCP; `agent_server.py`, `agent_keys.py`, `save_approval.py`, and `save_batch.py` are the agent server
- `src/snitt_google_sheets/` — gspread + OAuth/SA auth + `snitt-sheets-mcp`
- `src/snitt_anidb/` — paced AniDB UDP client + `snitt-anidb-mcp`
- `src/snitt_crunchyroll/` — unofficial Crunchyroll client + `snitt-crunchyroll-mcp`
- `tests/fixtures/` — sanitized HTML/JSON samples
- `.claude/skills/` — agent skills for Snitt sheets, shared by Claude Code, Cursor, and Grok Build
- `docs/agent-mcp.md` — home server setup of the agent server; with `docs/snitt-agent-mcp.service.example` (systemd) and `docs/snitt-agent.md.example` (subagent)
- `requirements-agent.txt` — pinned packages of the agent server, exported from `uv.lock`
- `docs/google-sheets-oauth.md` — first-run browser OAuth
- `docs/anidb-mcp.md` — AniDB credentials, registration, flood/ban, license choice
- `docs/crunchyroll-mcp.md` — Crunchyroll token file, watchlist/playhead, ToS note
- `README.hu.md` and `docs/*.hu.md` — Hungarian versions; `tests/test_docs.py` checks that each guide has the same headings, commands, and code names in both languages
- `docs/cursor-mcp.json.example` — Cursor mcp.json (snitt + sheets + anidb + crunchyroll + anilist + mal; space-free symlink)
- `docs/cursor-mcp-bash-wrapper.json.example` — bash `-lc` alternative
- Project store: `docs/anilist-mal-mcp-setup.md` — AniList/MAL OAuth + MCP setup (HU+EN)
