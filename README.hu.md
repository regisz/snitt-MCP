# snitt-client

[In English](README.md) — a teljes leírás angolul van, ez a rövid változata.

Python-könyvtár, parancssori program és helyi MCP-szerverek a Snitt.hu adatlapjainak olvasásához, ellenőrzéséhez és jóváhagyott mentéséhez. Mellé Google
Sheets-, AniDB- és Crunchyroll-segédek.

Minden mentés előtt van terv (`plan-…`), és írni csak külön engedéllyel ír (`--allow-save`, az MCP-ben `allow_save=true`).

## Telepítés

```bash
cd /home/balage/devel-magan/snitt-mcp
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,mcp]"
```

A Snitt-belépés sütivel működik: `SNITT_COOKIE` változó, vagy a `~/.snitt-hu-downloader.cfg` első sora. Ne másold chatbe.

## Kipróbálás

Ezek nem mentenek semmit:

```bash
snitt fetch --slug nyarido-szamitas
snitt plan-genre --slug nyarido-szamitas --name thriller
snitt list-trailers --slug nyarido-szamitas
```

Az összes parancs: `snitt --help`. Az MCP-eszközök listája és az adatlapszabályok az angol `README.md`-ben vannak.

## Útmutatók

- [Simeon alügynökének szervere a home-serveren](docs/agent-mcp.hu.md)
- [AniDB](docs/anidb-mcp.hu.md)
- [Crunchyroll](docs/crunchyroll-mcp.hu.md)
- [Google Sheets belépés](docs/google-sheets-oauth.hu.md)
