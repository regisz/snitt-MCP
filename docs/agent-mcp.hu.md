# Snitt MCP Simeon alügynökének (home-server)

[In English](agent-mcp.md)

A `snitt-agent-mcp` HTTP-n, a `127.0.0.1:8765` címen adja a Snitt-eszközöket, kulccsal. Csak a home-serveren futó program éri el, a netre semmi nem
kerül ki. Mentéskor külön Telegram-boton kér tőled jóváhagyást; bot nélkül csak olvasni és tervezni tud. A laptop `snitt-mcp` szervere ettől független.

A felhős chateknek szánt nyilvános (HTTPS, OAuth) változat a `snitt-public-remote` branch-en van.

## Mi védi a mentést

Simeon engedélykérés nélkül fut, ezért a modellre nem lehet rábízni a jóváhagyást. A kapu a programban van, a HTTP-rétegben:

- Minden mentő kérés megáll, és egy **külön bot** elküldi neked, pontosan mi menne a Snittre. Csak a „Mentés” gombod engedi tovább, egyszer, 15 percen belül.
- Az összetartozó mentések egy számozott listában, egyetlen kérdéssel jönnek (`snitt_apply_batch`, `snitt_apply_repair`). A program előbb küldés nélkül feljegyzi
  a pontos kéréseket, és a jóváhagyásod után csak azok mennek ki. Ha valamelyik eltér, az és a többi már nem megy el. Minden törléshez külön kérdés tartozik.
- Új adatlaphoz két jóváhagyás kell: az egyik létrehozza, a másik mindarra vonatkozik, ami rákerül.
- Csak a te Telegram-azonosítódról jövő gombnyomás számít. A chatbe vagy egy weboldalra írt „jóváhagyom” nem.
- A bot kulcsa és a Snitt-süti a `snitt-mcp` felhasználóé. Simeon a `balage` felhasználóval fut, ezért nem tudja elolvasni őket.
- Az üzenetet a program írja, nem a modell. A számmal jelölt elemet (címke, trailer, szereplő, epizód, link) előbb megnevezi; ha nem tudja, nem kérdez és nem ment.
  A láthatatlan és irányváltó karaktereket kiírja.
- Ha nem válaszolsz, hiba van, vagy újraindul a szolgáltatás, akkor nem ment.
- Értékelést a véleménnyel együtt tud törölni. A kérdés a teljes szöveget mutatja, így a Telegramon marad belőle másolat.
- Adatlapot, linket, epizódot és filmnézést nem tud törölni, posztert nem tud feltölteni.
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
sudo python3 -m venv /opt/snitt-mcp && sudo /opt/snitt-mcp/bin/pip install --require-hashes -r /usr/local/src/snitt-mcp/requirements-agent.txt
```

A forrás a rendszergazdáé, hogy Simeon ne írhasson bele abba, ami a sütivel fut:

```bash
sudo /opt/snitt-mcp/bin/pip install --no-deps --force-reinstall /usr/local/src/snitt-mcp
```

```bash
sudo install -m 644 /usr/local/src/snitt-mcp/docs/snitt-agent-mcp.service.example /etc/systemd/system/snitt-agent-mcp.service
```

### 2. Süti

A laptopon:

```bash
scp ~/.snitt-hu-downloader.cfg home-server:.snitt-suti
```

A home-serveren:

```bash
sudo install -d -m 700 /etc/snitt-mcp && sudo install -m 600 ~/.snitt-suti /etc/snitt-mcp/cookie && rm ~/.snitt-suti
```

### 3. Telegram-bot és Simeon alügynöke

1. A Telegramban a @BotFathernél a `/newbot` paranccsal készíts egy **új** botot. Ne azt használd, amelyen Simeonnal beszélsz. A kulcsát ne írd be
   Simeonnak vagy más chatbe.
2. A home-serveren írd be a kulcsot (a nano fájljába, egyetlen sorként):

```bash
sudo install -m 600 /dev/null /etc/snitt-mcp/telegram && sudo nano /etc/snitt-mcp/telegram
```

3. Írj egy üzenetet az új botnak, majd kérdezd le az azonosítódat:

```bash
sudo env SNITT_TELEGRAM_FILE=/etc/snitt-mcp/telegram /opt/snitt-mcp/bin/snitt-agent-mcp telegram-id
```

4. Ha a kiírt név a tiéd, írd a számot a fájl második sorába:

```bash
sudo nano /etc/snitt-mcp/telegram
```

5. Indítsd el:

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now snitt-agent-mcp && systemctl status snitt-agent-mcp --no-pager
```

6. Készíts kulcsot Simeonnak, és tedd a `~/.config/snitt/mcp.key` fájlba. Ez a kulcs csak olvasni és mentést kérni tud:

```bash
sudo -u snitt-mcp env SNITT_AGENT_STATE_DIR=/var/lib/snitt-mcp /opt/snitt-mcp/bin/snitt-agent-mcp add-key Simeon
```

```bash
install -d -m 700 ~/.config/snitt && install -m 600 /dev/null ~/.config/snitt/mcp.key && nano ~/.config/snitt/mcp.key
```

7. Az alügynök leírója:

```bash
cp /usr/local/src/snitt-mcp/docs/snitt-agent.md.example ~/marveen/.claude/agents/snitt.md
```

A Snitt MCP-t máshova (`claude mcp add`, `.mcp.json`) ne vedd fel, így csak ez az alügynök kapja meg. Ha a minta egy frissítésben változik, másold át újra.

## Kezelés

A home-serveren érdemes rövidíteni:

```bash
snitta() { sudo -u snitt-mcp env SNITT_AGENT_STATE_DIR=/var/lib/snitt-mcp /opt/snitt-mcp/bin/snitt-agent-mcp "$@"; }
```

| Parancs | Mire való |
|---|---|
| `snitta keys` | kulcsok név szerint |
| `snitta revoke Simeon` | kulcs visszavonása, azonnal |
| `snitta resume-saves` | mentések engedélyezése a „Minden mentés leállítása” után |

**Teljes leállítás:** `sudo systemctl disable --now snitt-agent-mcp`

**Frissítés** a GitHubról, a home-serveren:

```bash
cd /usr/local/src/snitt-mcp && sudo git pull --ff-only && sudo rm -rf build && sudo /opt/snitt-mcp/bin/pip install --require-hashes -r requirements-agent.txt && sudo /opt/snitt-mcp/bin/pip install --no-deps --force-reinstall . && sudo systemctl restart snitt-agent-mcp
```

Ha a szolgáltatásfájl is változott, másold be újra az 1. lépés `install` parancsával, majd `sudo systemctl daemon-reload`.

**Lejárt süti:** ismételd meg a 2. lépés süti-parancsait, majd `sudo systemctl restart snitt-agent-mcp`.

## Fejlesztőknek

- A szerver fejlesztéshez Windowson is elindul. A `SNITT_AGENT_STATE_DIR` a felhasználói mappádban legyen: ott a fájlmód nem működik, a kulcsokat a mappa jogai védik.
- Az eszközök a `create_mcp()`-ből jönnek. Az új `readOnlyHint` vagy `snitt_plan_*` eszköz magától megjelenik. A `snitt_apply_*` eszköz jóváhagyással jelenik meg.
- Ha egy olvasó eszköz új Snitt-oldalt nyit meg, vedd fel a `SNITT_PATH_RE` mintába (`agent_server.py`), különben a szerver elutasítja.
- Új mentés címe a `WRITE_PATHS` listába kell (`save_approval.py`). Ha számmal jelölt elemet módosít, a `describe_target` nevezze meg.
- Több kérést küldő mentés nem lehet köteg lépése. A `save_batch.py` a javítást egyenkénti mentésekre bontja.
- A szerver csomagjait a `requirements-agent.txt` rögzíti. Ha az `uv.lock` változik, készítsd el újra:
  `uv export --frozen --no-dev --extra mcp --no-emit-project -o requirements-agent.txt`
