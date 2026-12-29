# Snitt MCP a home-serveren

A `snitt-remote-mcp` HTTP-n, a `127.0.0.1:8765` címen adja a Snitt-eszközöket. Két módja van, egyszerre csak az egyik futhat:

| | Helyi mód (Simeon alügynöke) | Nyilvános mód (felhős chatek) |
|---|---|---|
| Ki éri el | csak a home-serveren futó program, kulccsal | Claude, Cursor, Grok, Gemini, OAuth-tal |
| Mentés | van, de mindegyiket te hagyod jóvá Telegramon | nincs |
| Kell hozzá | külön Telegram-bot | Tailscale Funnel |

A laptop `snitt-mcp` szervere mindkettőtől független.

## Mi védi a mentést a helyi módban

Simeon engedélykérés nélkül fut, ezért a modellre nem lehet rábízni a jóváhagyást. A kapu a programban van, a HTTP-rétegben:

- Minden mentő kérés megáll, és egy **külön bot** elküldi neked, pontosan mi menne a Snittre. Csak a „Mentés” gombod engedi tovább, egyszer, 15 percen belül.
- Csak a te Telegram-azonosítódról jövő gombnyomás számít. A chatbe vagy egy weboldalra írt „jóváhagyom” nem.
- A bot kulcsa és a Snitt-süti a `snitt-mcp` felhasználóé. Simeon a `balage` felhasználóval fut, ezért nem tudja elolvasni őket.
- Az üzenetet a program írja, nem a modell. A számmal jelölt elemet (címke, trailer, szereplő, epizód, link) előbb megnevezi; ha nem tudja, nem kérdez és nem ment.
  A láthatatlan és irányváltó karaktereket kiírja.
- Ha nem válaszolsz, hiba van, vagy újraindul a szolgáltatás, akkor nem ment.
- Adatlapot, linket, epizódot, véleményt és filmnézést nem tud törölni, posztert nem tud feltölteni.
- Egyszerre legfeljebb 3 nyitott mentés és óránként 60 kérdés lehet. A „Minden mentés leállítása” gomb addig tilt, amíg a szerveren fel nem oldod.

**Ami kockázat marad:**

- A gomb előtt tényleg el kell olvasnod az üzenetet. Rossz, de szabályosnak látszó mentést csak te tudsz kiszűrni.
- A `balage` felhasználó tagja a `sudo` csoportnak. A jelszót kéri, de ha Simeont feltörik, a következő `sudo` jelszavadat elkaphatja. A `sudo`-s parancsokat ezért
  ne Simeon munkamenetében futtasd.
- Ha egy oldalba rejtett utasítás az alügynököt félrevezeti, a válaszában Simeonnak is hazudhat. Ezért az alügynöknek csak Snitt-eszközei legyenek.
- A mentések szövege átmegy a Telegramon.

## Telepítés

A kód a GitHubról jön (nyilvános repó, nem kell hozzá kulcs). A Snitt-süti **soha nem kerülhet a repóba**, azt külön kell átmásolni.

### 1. A home-serveren: kód és program

```bash
sudo git clone https://github.com/regisz/snitt-MCP.git /usr/local/src/snitt-mcp
```

```bash
sudo adduser --system --group --no-create-home --home /nonexistent snitt-mcp
```

```bash
sudo python3 -m venv /opt/snitt-mcp && sudo /opt/snitt-mcp/bin/pip install --require-hashes -r /usr/local/src/snitt-mcp/requirements-remote.txt
```

A forrás a rendszergazdáé, hogy Simeon ne írhasson bele abba, ami a sütivel fut:

```bash
sudo /opt/snitt-mcp/bin/pip install --no-deps --force-reinstall /usr/local/src/snitt-mcp
```

```bash
sudo install -m 644 /usr/local/src/snitt-mcp/docs/snitt-remote-mcp.service.example /etc/systemd/system/snitt-remote-mcp.service
```

### 2. Süti és jelszó

A laptopon:

```bash
scp ~/.snitt-hu-downloader.cfg home-server:.snitt-suti
```

A home-serveren:

```bash
sudo install -d -m 700 /etc/snitt-mcp && sudo install -m 600 ~/.snitt-suti /etc/snitt-mcp/cookie && rm ~/.snitt-suti
```

### 3. Simeon alügynöke (helyi mód)

1. A Telegramban a @BotFathernél a `/newbot` paranccsal készíts egy **új** botot. Ne azt használd, amelyen Simeonnal beszélsz. A kulcsát ne írd be
   Simeonnak vagy más chatbe.
2. A home-serveren írd be a kulcsot (a nano fájljába, egyetlen sorként):

```bash
sudo install -m 600 /dev/null /etc/snitt-mcp/telegram && sudo nano /etc/snitt-mcp/telegram
```

3. Írj egy üzenetet az új botnak, majd kérdezd le az azonosítódat:

```bash
sudo env SNITT_TELEGRAM_FILE=/etc/snitt-mcp/telegram /opt/snitt-mcp/bin/snitt-remote-mcp telegram-id
```

4. Ha a kiírt név a tiéd, írd a számot a fájl második sorába:

```bash
sudo nano /etc/snitt-mcp/telegram
```

5. Indítsd el:

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now snitt-remote-mcp && systemctl status snitt-remote-mcp --no-pager
```

6. Készíts kulcsot Simeonnak, és tedd a `~/.config/snitt/mcp.key` fájlba. Ez a kulcs csak olvasni és mentést kérni tud:

```bash
sudo -u snitt-mcp env SNITT_REMOTE_STATE_DIR=/var/lib/snitt-mcp /opt/snitt-mcp/bin/snitt-remote-mcp add-local-key --name Simeon
```

```bash
install -d -m 700 ~/.config/snitt && install -m 600 /dev/null ~/.config/snitt/mcp.key && nano ~/.config/snitt/mcp.key
```

7. Az alügynök leírója:

```bash
cp /usr/local/src/snitt-mcp/docs/snitt-agent.md.example ~/marveen/.claude/agents/snitt.md
```

A Snitt MCP-t máshova (`claude mcp add`, `.mcp.json`) ne vedd fel, így csak ez az alügynök kapja meg.

## Nyilvános mód a felhős chatekhez

A szolgáltatásfájlban cseréld ki a Telegram két sorát az `EnvironmentFile` sorra, ahogy ott le van írva.

- A routeren nem kell portot nyitni. A szerver csak a `127.0.0.1:8765` címen figyel, a Tailscale Funnel teszi ki HTTPS-en.
- Minden chat OAuth-tal lép be, és a böngészőben a te jelszavad engedélyezi. Token nélkül minden MCP-hívás 401-et kap.
- Csak ismert visszatérési cím regisztrálhat: Claude, Cursor (felhős ügynök) és Gemini. Mást neked kell felvenned.
- 5 hibás jelszó után a jóváhagyó oldal 15 percre zárol. Ezt idegen is kiválthatja; a már csatlakozott chatek közben működnek.
- Mentés ellen három réteg van: az `apply` eszközök nincsenek benne, a Snitt-kliens csak GET kérést küld, és azt is csak a felsorolt oldalakra.
- Fájlnevet nem fogad el. A Snitt űrlaptokenjeit kiveszi a válaszokból.
- Saját, jogok nélküli felhasználó futtatja, amely nem látja a home mappákat és a helyi hálózatot.

A `*.ts.net` név nyilvános tanúsítványnaplóba kerül, ezért semleges gépnevet adj. A csatlakoztatott chat szolgáltatója látja, amit a chat a Snittről olvas.

A jóváhagyó oldal jelszava. Új, máshol nem használt jelszó legyen, legalább 14 karakter:

```bash
sudo install -d -o snitt-mcp -g snitt-mcp -m 700 /var/lib/snitt-mcp && sudo -u snitt-mcp env SNITT_REMOTE_STATE_DIR=/var/lib/snitt-mcp /opt/snitt-mcp/bin/snitt-remote-mcp set-password
```

### Tailscale

A telepítő a Tailscale hivatalos szkriptje. A `--hostname` lesz a nyilvános név eleje.

```bash
curl -fsSL https://tailscale.com/install.sh | sh
```

```bash
sudo tailscale up --hostname=otthon
```

A kiírt linken lépj be. A gép teljes neve (`otthon.<tailnet>.ts.net`):

```bash
tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))'
```

### Indítás

Ez a gép nevéből beírja a címet, és elindítja a szervert:

```bash
echo "SNITT_REMOTE_URL=https://$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')" | sudo tee /etc/snitt-mcp/env
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now snitt-remote-mcp && systemctl status snitt-remote-mcp --no-pager
```

Csak ha fut, akkor tedd ki a netre. Az első alkalommal böngészőben kell engedélyezni a Funnelt:

```bash
sudo tailscale funnel --bg 8765
```

### Ellenőrzés a laptopról

Ennek `401`-et kell adnia (a nevet írd át):

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://otthon.TAILNET.ts.net/mcp
```

### Chatek csatlakoztatása

A cím mindenhol `https://otthon.TAILNET.ts.net/mcp`. A megnyíló „Snitt MCP” oldalon nézd meg a visszatérési címet, és írd be a jelszót. Csak olyan
kérést hagyj jóvá, amelyet épp te indítottál.

- **Claude:** Settings → Connectors → Add custom connector, csak a címmel.
- **Cursor (felhős ügynök):** az MCP-beállításokban új HTTP-szerver a címmel, fejléc nélkül.
- **Grok:** grok.com/connectors → New Connector → Custom. A visszatérési címét nem találtuk leírva, ezért elsőre várhatóan elutasítja; lásd lent.
- **Gemini:** Settings → Connectors → Custom. Ha Client ID-t és Client secretet kér, másold ki a „Redirect URI” értéket, és készíts hozzá egyet
  az `add-client` paranccsal.

#### Ha egy chat visszatérési címét elutasítja

A napló kiírja a címet. Csak akkor engedélyezd, ha a chat saját oldalára mutat:

```bash
sudo journalctl -u snitt-remote-mcp -n 50 --no-pager | grep 'not allowed'
```

## Kezelés

A home-serveren érdemes rövidíteni:

```bash
snittr() { sudo -u snitt-mcp env SNITT_REMOTE_STATE_DIR=/var/lib/snitt-mcp /opt/snitt-mcp/bin/snitt-remote-mcp "$@"; }
```

| Parancs | Mire való |
|---|---|
| `snittr clients` | csatlakozott chatek és helyi kulcsok |
| `snittr revoke ID` | egy chat kizárása, azonnal |
| `snittr revoke --all` | minden chat kizárása |
| `snittr allow-redirect URI` | újabb visszatérési cím engedélyezése |
| `snittr add-client --name Gemini --redirect-uri URI` | Client ID és secret készítése; a secret csak ekkor látszik |
| `snittr resume-saves` | mentések engedélyezése a „Minden mentés leállítása” után |
| `snittr set-password` | új jelszó; a már csatlakozott chatek bent maradnak |

Azonnali lekapcsolás a netről (minden Funnel- és Serve-beállítást töröl a gépen):

```bash
sudo tailscale funnel reset
```

**Frissítés** a GitHubról, a home-serveren:

```bash
cd /usr/local/src/snitt-mcp && sudo git pull --ff-only && sudo rm -rf build && sudo /opt/snitt-mcp/bin/pip install --require-hashes -r requirements-remote.txt && sudo /opt/snitt-mcp/bin/pip install --no-deps --force-reinstall . && sudo systemctl restart snitt-remote-mcp
```

Ha a szolgáltatásfájl is változott, másold be újra az 1. lépés `install` parancsával, majd `sudo systemctl daemon-reload`.

**Lejárt süti:** ismételd meg a 2. lépés süti-parancsait, majd `sudo systemctl restart snitt-remote-mcp`.

## Fejlesztőknek

- Az eszközök a `create_mcp()`-ből jönnek. Az új `readOnlyHint` vagy `snitt_plan_*` eszköz magától megjelenik. A `snitt_apply_*` csak a helyi módban van meg, jóváhagyással.
- Ha egy olvasó eszköz új Snitt-oldalt nyit meg, vedd fel a `SNITT_PATH_RE` mintába (`remote_server.py`), különben a szerver elutasítja.
- Új mentés címe a `WRITE_PATHS` listába kell (`save_approval.py`). Ha számmal jelölt elemet módosít, a `describe_target` nevezze meg.
- A szerver csomagjait a `requirements-remote.txt` rögzíti. Ha az `uv.lock` változik, készítsd el újra:
  `uv export --frozen --no-dev --extra mcp --no-emit-project -o requirements-remote.txt`
