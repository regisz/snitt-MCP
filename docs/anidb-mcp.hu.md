# AniDB: vékony MCP és UDP-kliens

[In English](anidb-mcp.md)

A `snitt_anidb` / `snitt-anidb-mcp` beállítása és a licencválasztás oka.

## Licenc és könyvtárválasztás

**Döntés: saját, minimális UDP-réteg (MIT-kompatibilis ezzel a repóval), nem a PyPI-s `anidb-client`.**

| Lehetőség | Megjegyzés |
|--------|--------|
| **`anidb-client` (PyPI)** | Kiforrott, figyel a kérések ütemére, van mylist-segédje. **GPL-3.0-or-later**; Python **≥ 3.14.5**; hozza a `pycryptodome` és az `sqlalchemy` csomagot. A helyi `.venv` 3.14.x, ezért a verzió rendben van, de **GPL-es kód Balázs kifejezett jóváhagyása nélkül nem kerülhet a fő csomagba**. |
| **Saját `snitt_anidb` (ezt választottuk)** | Vékony, csak a standard könyvtárra épülő UDP, szigorú ütemkorláttal, tiltás utáni zárral és kapuzott `MYLISTADD`-del. Nincs GPL-függőség. Illik a közös könyvtár + vékony MCP mintához. |

Ha Balázs később jóváhagyja a GPL-t, az `anidb-client` ugyanezen MCP-felület mögé tehető; a forrását jóváhagyás nélkül ne másold ebbe a repóba.

## Kliens regisztrálása az AniDB-n (kötelező)

Az UDP `AUTH` parancshoz **regisztrált** `client` / `clientver` kell:

1. Olvasd el az [UDP API Definition](https://wiki.anidb.net/UDP_API_Definition) oldalt (protover **3**).
2. Regisztrálj új kliensnevet az ottani linkeken („register it here and here”) vagy az [UDP Clients](https://wiki.anidb.net/UDP_Clients) oldalról (más program nevét **ne** használd).
3. A név szabályai: csak kisbetűs `a-z`, **4–16** karakter (például `snittanidb`).
4. A `clientver` induljon `1`-ről; emeld minden kiadásnál, amely a protokoll használatán változtat.

Az AUTH a weboldal jelszavát használja. A profil „API password” mezője csak a választható ENCRYPT-hez kell, azt itt nem használjuk.

## Belépési adatok (honnan jön a jelszó)

**A weboldal jelszavát soha ne tedd az `mcp.json`-ba vagy a gitbe.** Az env és a cfg helyett jelszótárcát vagy helyi, `0600` jogú fájlt használj.

Nem titkos azonosítók (ENV vagy `~/.config/snitt/anidb.cfg`):

- `ANIDB_USER`
- `ANIDB_CLIENT` — a regisztrált kliensnév
- `ANIDB_CLIENTVER` — egész szám
- `ANIDB_PROTOVER` — nem kötelező, alapértéke `3`
- `ANIDB_CONFIG_FILE` — nem kötelező, az azonosító-fájl más útvonala
- `ANIDB_PASS_FILE` — nem kötelező, a jelszófájl más útvonala (alapból `~/.config/snitt/anidb.pass`)

### A jelszó keresésének sorrendje (AUTH / betöltés)

1. **A folyamat memóriája** — az `anidb_set_password` MCP-eszköz (csak `{ok, ready}` a válasza; a jelszót nem írja ki és nem naplózza), vagy ha ebben a folyamatban már betöltődött.
2. **Secret Service / KWallet** — előbb `secret-tool` (libsecret), aztán tartalékként `kwallet-query`.
3. **Helyi fájl** — `~/.config/snitt/anidb.pass` (sima szöveg, **`0600`** jog kötelező; ha más is olvashatja, elutasítja). Windowson ehelyett a fájl hozzáférési listáját (ACL) nézi: csak neked, a SYSTEM-nek és a rendszergazdáknak lehet hozzáférése. Ez nem azonos az azonosítókat tartalmazó `anidb.cfg` fájllal.
4. **`getpass`** — csak interaktív parancssorban (`AniDBClient(interactive=True)` / `snitt-anidb session-status`).
5. **Elavult végső lehetőség:** `ANIDB_PASS` vagy a cfg `pass`/`password` mezője — még beolvassa, de új beállításhoz ne használd.

A memóriát és a munkamenetet az `anidb_clear_credentials` törli (ha tud, UDP `LOGOUT`-ot is küld). Az MCP újraindítása is törli a memóriát; a tárca és a fájl a következő AUTH-nál újra használható.

Ha sehol nincs jelszó (és nem interaktív), az AUTH hibaüzenete az `anidb_set_password` / `secret-tool` / `anidb.pass` lehetőségekre mutat.

### Zárolt jelszótárca

A tárca olvasása előtt a kliens megnézi az alapértelmezett Secret Service gyűjtemény `Locked` D-Bus tulajdonságát (`busctl`, ha nincs, `gdbus`). Ez soha nem nyit feloldó ablakot. KDE Plasma 6 alatt ez a gyűjtemény a KWallet `kdewallet` tárcája (a `ksecretd` szolgálja ki).

- **Zárolt:** a `secret-tool` / `kwallet-query` keresés kimarad, mert feloldó ablakot nyitna, és az 5 másodperces időkorlátig várna. A jelszófájl és az elavult env/cfg jelszó ilyenkor is működik.
- **Máshol sincs jelszó:** az AUTH-ot igénylő eszközök válasza `ok: false`, `code: "wallet_locked"`, `error_type: "AniDBWalletLockedError"`, egy `action` szöveg az ügynöknek (kérje meg a felhasználót a feloldásra, próbálja újra egyszer, ne ismételgesse) és egy `unlock_command`:

  ```bash
  secret-tool lookup service snitt-anidb username YOUR_USER >/dev/null
  ```

  Terminálban futtatva megnyitja a feloldó ablakot, és nem ír ki semmit.
- **Állapot:** az `anidb_session_status` kiírja: `wallet: "locked" | "unlocked" | "unavailable"` (nincs UDP, nincs ablak).
- **Parancssor:** a `snitt-anidb session-status` ugyanezt a JSON-t írja ki, és `getpass` kérdés helyett **3**-as kóddal lép ki.

A betöltött jelszó a folyamat memóriájában marad, ezért a tárca későbbi zárolása nem zavarja a futó MCP-szervert.

Néhány MCP-gazda (például a Claude asztali alkalmazás) minimális környezettel indítja a szervereket, `DBUS_SESSION_BUS_ADDRESS` / `XDG_RUNTIME_DIR` nélkül. A tárcakezelő ilyenkor a szokásos `/run/user/<uid>/bus` címet kapja, ha az a socket létezik és a felhasználóé; ha nem, a tárca `unavailable` állapotú.

### Tárolás a `secret-tool` paranccsal (KDE/Manjaro alatt ajánlott)

```bash
# egyszer kérdez; az asztali jelszótárcába ment (Secret Service → gyakran KWallet)
secret-tool store --label='AniDB (snitt)' service snitt-anidb username YOUR_USER
```

A kliens ezekkel a mezőkkel keres: `service=snitt-anidb`, `username=<ANIDB_USER>`.

Ha a Secret Service üres, natív KWallet-bejegyzés is használható: tárca `kdewallet`, mappa `Passwords`, bejegyzés `snitt-anidb/<username>` (`kwallet-query`).

### Helyi jelszófájl

```bash
install -m 600 /dev/null ~/.config/snitt/anidb.pass
# a weboldal jelszava egyedül, egy sorban (idézőjel nélkül); soha ne commitold
```

Windowson (PowerShell); a felhasználói mappádban lévő fájl jogai általában eleve megfelelők:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.config\snitt"
notepad "$env:USERPROFILE\.config\snitt\anidb.pass"
```

Azonosító cfg (jelszó nélkül):

```ini
# ~/.config/snitt/anidb.cfg
user=YOUR_USER
client=snittanidb
clientver=1
# protover=3
# pass=  # elavult — inkább secret-tool / anidb.pass / anidb_set_password
```

## Ütemkorlát és tiltás utáni zár

A kliens betartja a wiki terhelésvédelmi szabályait:

- Az első csomagok után: **≥ 2 mp** két csomag között
- Tartós forgalomnál (≥ 5 csomag az utolsó szünet óta): **≥ 4 mp**
- MCP-folyamatonként **egy** közös munkamenet és socket
- `504` / `555`, ACCESS DENIED, időtúllépés vagy értelmezhetetlen válasz után **zár**: minden további hívás leáll az `anidb_reset_ban_latch` hívásáig (ez csak a helyi zárat oldja)

Tiltás után ne próbálkozz vakon (az eldobott csomagok is beleszámítanak az ütembe).

## Telepítés

```bash
cd /home/balage/devel-magan/snitt-mcp   # szóköz nélküli szimbolikus link
source .venv/bin/activate
pip install -e ".[all]"   # az mcp is benne van; az anidb csak a standard könyvtárat használja
```

Belépési pontok: `snitt-anidb-mcp` (stdio MCP), `snitt-anidb` (parancssori segédek).

## Cursor `mcp.json` részlet

`ANIDB_PASS` soha ne kerüljön az `mcp.json`-ba. Használj tárcát vagy `anidb.pass` fájlt, vagy a szerver indulása után hívd meg az `anidb_set_password` eszközt:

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

Vagy hagyd el az `env` részt, és használd a `~/.config/snitt/anidb.cfg` fájlt (`pass` akkor se legyen benne).

### Így használja Balázs a Cursor chatben

1. Az `mcp.json`-ban csak a felhasználó, a kliens és a clientver legyen (jelszó nem).
2. Egyszer: `secret-tool store … service snitt-anidb username …` **vagy** `~/.config/snitt/anidb.pass` `0600` joggal **vagy** minden MCP-indítás után `anidb_set_password`.
3. Töltsd újra az MCP-t, vagy indítsd újra a `snitt-anidb` szervert.
4. Ha csak memóriában tárolod: kérd meg az ügynököt, hogy hívja meg az `anidb_set_password` eszközt (a várt válasz `{ "ok": true, "ready": true }`; a jelszó nem szerepelhet benne). A tárca és a fájl AUTH-nál magától betöltődik.
5. Ezután jöhet az `anidb_session_status`, a keresés és a mylist (a munkamenet abban az MCP-folyamatban marad).
6. Ha kell: az `anidb_clear_credentials` törli a memóriában lévő jelszót és a munkamenetet (a tárcát és a fájlt nem).

## MCP-eszközök

| Eszköz | Szerep |
|------|------|
| `anidb_session_status` | helyi állapot (nincs UDP) |
| `anidb_set_password` | jelszó tárolása a folyamat memóriájában (csak `ok`/`ready`) |
| `anidb_clear_credentials` | a memóriában lévő jelszó és a munkamenet törlése |
| `anidb_lookup_anime` | `ANIME` `aid` vagy pontos `aname` alapján |
| `anidb_lookup_episode` | egyetlen `EPISODE` `eid` vagy `aid`+`epno` alapján (és `snitt_fields` megfeleltetés); nem évadlista |
| `anidb_mylist_get` | korlátozott `MYLIST` |
| `anidb_mylist_stats` | `MYLISTSTATS` |
| `anidb_plan_mark_watched` | `MYLISTADD` előnézet, küldés nélkül |
| `anidb_mark_watched` | kapuzott írás (`allow_save=true`) |
| `anidb_plan_set_watched_date` | `MYLISTADD` módosítás előnézete a megnézés dátumához |
| `anidb_set_watched_date` | kapuzott `MYLISTADD` módosítás (`allow_save=true`) |
| `anidb_plan_vote` | `VOTE` előnézet (felületi 1–10 → `value=stars*100`; alapból végleges) |
| `anidb_vote` | kapuzott `VOTE` (`allow_save=true`; ideiglenes szavazathoz `temporary=true`) |
| `anidb_reset_ban_latch` | a helyi zár feloldása |

### Megnézés dátuma (`viewdate`)

Az AniDB mylist felületén: **Watched Yes** és csak dátum (`dd.mm.yyyy`; időpont nincs). UDP-n (a wiki `MYLISTADD` választható paraméterei):

- `edit=1`
- `viewed=1` (kell, különben a `viewdate` nem számít)
- `viewdate={int4}` — unix másodperc
- Lehetőleg `lid=…&edit=1` (kevésbé terheli a szervert); ha nincs, `aid` + `generic=1` + `epno`

Az eszköz **csak dátumot** fogad: `YYYY-MM-DD` vagy a felület szerinti `dd.mm.yyyy`. Ebből `viewdate` lesz, **00:00:00 UTC** időponttal. A `state` és a többi választható mező módosításkor kimarad, így a meglévő értékük megmarad (a wiki szerint a nem küldött mezők nem változnak).

A végleges szavazat UDP-n `VOTE type=1&id={aid}&value={stars*100}`. Az AniDB a sorozat befejezéséig elutasítja (`363 PERMVOTE NOT ALLOWED`); ilyenkor ideiglenes szavazatot használj.

Hozzávetőleges keresés **nincs** (UDP-n nem oldható meg biztonságosan, túlterhelés nélkül; pontos nevet vagy aid-et adj meg).

Teljes epizódlistához **ne** hívd sorozatban az `anidb_lookup_episode` eszközt egy egész évadra (túlterhelés, tiltás). Helyette az npm-es **`mal-mcp`** `get_anime_episodes` eszköze, aztán a `snitt_client.episode_titles` segédei / `snitt_plan_update_episode`.

## Éles forgalom szabálya

Az offline egységtesztek csak a `MockUdpTransport`-ot használják. Ügynök **nem** küldhet hitelesített UDP-t, amíg Balázs meg nem adja a belépési adatokat, **és** kifejezetten nem engedélyezi az első éles hívást.
