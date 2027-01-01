# snitt-mcp: szabályok az MI-ügynököknek

Közös fájl a Groknak, a Cursornak és a Claude Code-nak. A `CLAUDE.md` csak ezt importálja, ezért itt szerkeszd. Balázzsal magyarul beszélj.

## Előbb ezt olvasd el

- **Snitt-adatlap** ellenőrzése, kitöltése vagy javítása (linkek, címkék, műfajok, figyelmeztető címkék, szereplők, stáb, leírás, IMDb):
  `.claude/skills/snitt-adatlap/SKILL.md`. Akkor is olvasd el, ha skillként nem töltődött be. Balázs döntései ott vannak, ne ide másold őket.
- **Egy adatlap szokásos javítása lépésenként, önellenőrzéssel:** `.claude/skills/snitt-adatlap-javitas/SKILL.md`. Ugyanezt adja a `snitt_guide`
  eszköz is. Az útmutató valódi helye `src/snitt_client/data/skills/`, ott szerkeszd; a másik fájl csak odamutat, de a fejlécük egyezzen.
- **Anime befejezése, értékelése, véleménye:** `.cursor/rules/anime-finish-sync-checklist.mdc`
- **Kedvenc jelölése:** `.cursor/rules/anime-favorite-sync.mdc`
- **Mezők, Gyártó, MAL-munkakörök és az MCP eszközei:** `README.md`, „Sheet rules” és „Tool names”.

Ha két leírás ellentmond egymásnak, szólj, és ne válassz csendben.

## Írás külső oldalakra

- A Snittre, a Google Sheetbe, a MAL-ra, az AniListre, az AniDB-re és a Crunchyrollra csak Balázs jóváhagyása után írj. Előbb mutasd meg a tervet
  (`plan_*`), és csak azután add át az `allow_save=true` vagy `allow_write=true` értéket.
- Írás után olvasd vissza az eredményt. Ha valami kimaradt vagy zárolt, mondd meg.
- Sütit, jelszót és tokent ne írj ki, ne naplózz, és ne tegyél a repóba vagy az `mcp.json`-ba.

## Fejlesztés

- Telepítés: `uv sync`. Ez az MCP-csomagokat is telepíti. A `uv sync --no-dev` kihagyja őket, és attól az MCP-szerverek nem indulnak el.
- Tesztek: `.venv/bin/python -m pytest -q`. A teszt nem érhet el éles oldalt és valódi jelszótárcát.
- Új Snitt-írást csak a valódi űrlap alapján építs be: legyen terv, `allow_save` kapu és mentés utáni visszaolvasás.
- Ha MCP-eszköz, eszközleírás vagy az MCP kezdő leírása változik, emeld a `SNITT_MCP_CATALOG_REV` értékét a `README.md`-ben és a
  `docs/cursor-mcp.json.example` fájlban, és szólj Balázsnak, hogy a saját `mcp.json`-jában is emelje.
- Adatlapszabály változásakor a két skillt, a `README.md`-t és az `mcp_server.py` szabályait együtt módosítsd.
- A címkék egyetlen forrása a `src/snitt_client/data/snitt-tag-catalog.json`.
- A futó MCP-szerver csak újraindítás után használja az új kódot.
- A `snitt-agent-mcp` (Simeon a home-serveren) csak a felsorolt Snitt-címeket engedi át. Új olvasott oldalt az `agent_server.py` `SNITT_PATH_RE` mintájába,
  új mentést a `save_approval.py` `WRITE_PATHS` listájába vegyél fel. Ha az `uv.lock` változik, a `requirements-agent.txt` is; lásd `docs/agent-mcp.md`.
- Az útmutatók (`docs/*.md`) két nyelven vannak: `X.md` angol, `X.hu.md` magyar. A kettőt együtt módosítsd. A `tests/test_docs.py` a parancsokat, a fejezeteket
  és a kódneveket veti össze, a magyarázó szöveget nem.

## Git

- Commitolni és pusholni csak Balázs kérésére szabad.
- A commit szövege angol, az első sor `[IMP] snitt-client: …` vagy `[FIX] snitt-anidb: …` alakú.
