# Google Sheets böngészős OAuth (snitt-sheets)

[In English](google-sheets-oauth.md)

Közvetlen Sheets API a `gspread` csomaggal — **nincs CSV-export**. A frissítő token a lemezen marad; titkot soha ne másolj a chatbe.

**A Snitt.hu belépése ettől külön van:** süti / `SNITT_COOKIE` / `~/.snitt-hu-downloader.cfg` — **nem** böngészős OAuth.

## Egyszeri beállítás a Google Cloudban

1. Google Cloud Console → hozz létre egy projektet (vagy használj egy meglévőt).
2. Engedélyezd a **Google Sheets API**-t.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**.
4. Az alkalmazás típusa: **Desktop app**.
5. Töltsd le a JSON-t, és mentsd ide:

```text
~/.config/snitt/google-oauth-client.json
```

(vagy állítsd a `GOOGLE_SHEETS_OAUTH_CLIENT_SECRETS` változót a fájl útvonalára)

6. OAuth consent screen: ha az alkalmazás Testing állapotban van, vedd fel a Google-fiókodat tesztfelhasználónak.

## Első belépés (Balázs)

```bash
cd /home/balage/devel-magan/snitt-mcp
source .venv/bin/activate
pip install -e ".[sheets]"
snitt-sheets-auth
```

- Megnyílik az alapértelmezett böngésző → lépj be → engedélyezd a Sheets-hozzáférést.
- A token a `~/.config/snitt/google-oauth-token.json` fájlba kerül (ha lehet, 600-as jogokkal).
- Ellenőrzés böngésző nélkül: `snitt-sheets-auth --status`

Megadható útvonalak:

```bash
snitt-sheets-auth --client-secrets /path/to/client.json --token /path/to/token.json
```

## Futás közben (MCP / könyvtár)

A `GoogleSheetsClient` / `snitt-sheets-mcp` ebben a sorrendben keresi a hitelesítést:

1. OAuth felhasználói token (`GOOGLE_SHEETS_OAUTH_TOKEN` vagy `~/.config/snitt/google-oauth-token.json`); ha lejárt, megújítja
2. Tartalékként szolgáltatásfiók, ha van (`GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE` vagy `~/.config/snitt/google-service-account.json`)

Az MCP **nem** nyit böngészőt; ha nincs token, előbb futtasd a `snitt-sheets-auth` parancsot.

## Cursor

Lásd a `docs/cursor-mcp.json.example` fájlt (`snitt` + `snitt-sheets`). Az első belépés után töltsd újra az MCP-t.
