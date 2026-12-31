---
name: snitt-adatlap
description: >-
  Snitt.hu filmadatlap ellenőrzése, kitöltése és javítása: szereplők, stáb, címkék, műfajok, linkek, leírás, IMDb-azonosító.
  Use when checking, filling in or fixing a Snitt sheet (adatlap), adding or verifying címke or műfaj, adding cast or crew from MAL,
  or when the user sends a snitt.hu/filmek link or mentions Snitt tags, genres or figyelmeztető címke.
---

# Snitt adatlap

A Claude Code és a Cursor is innen, a `.claude/skills/` mappából olvassa. Ne készíts róla másolatot.

Egy adatlap javításának lépései és a végi önellenőrzés a `snitt-adatlap-javitas` skillben vannak (`snitt_guide` eszköz). Ott van a
Snitt súgójának kivonata is (11. rész).

A parancsok részletes szabályai (MAL-szerep → Snitt-munkakör, zárolt mezők, Gyártó) a Snitt MCP leírásaiban és a repo `README.md` „Sheet rules”
részében vannak. Itt a munkamenet, a címkézés és Balázs döntései állnak.

## Munkamenet

1. **Olvasás:** `snitt_plan_repair`, `snitt_fetch_sheet`, `snitt_list_cast`, `snitt_list_crew`, `snitt_list_descriptions`, `snitt_list_links`,
   `snitt_list_posters`, `snitt_list_trailers`, valamint a MAL szereplői és stábja. Az alapadatok (Gyártó, IMDb-azonosító, címek, bemutatók, hossz) a
   `snitt_fetch_sheet` `basic_data` részében vannak. Ami már fent van, azt ne vedd fel újra.
2. **Terv:** mutasd meg Balázsnak, mi hiányzik, mit vennél fel és mit hagynál ki. Jelezd, ha új művész jönne létre.
3. **Írás csak a jóváhagyása után**, `allow_save=true`-val. A `snitt_apply_repair`-nek mindig adj `only`-t, hogy csak a jóváhagyott lépések
   fussanak le.
4. **Ellenőrzés:** olvasd vissza, amit írtál. A kihagyott vagy zárolt mezőt mondd meg.

## Címkék és műfajok

- Ne találgass, és ne másold vakon egy másik évad címkéit. A címke magyarázatát a `snitt_resolve_tag` és a `snitt_list_tags` adja a mentett katalógusból
  (`src/snitt_client/data/snitt-tag-catalog.json`, `note` mező).
- Csak meghatározó elem kapjon címkét. Olyat ne vegyél fel, ami félrevezet vagy elárulja a cselekményt.
- Figyelmeztető címke (`warning`) felvehető, de külön eszközzel: `snitt_list_warnings` (mi van már fent), `snitt_plan_add_warning`,
  `snitt_apply_warning`. Az adatlapon magán nem látszik.
- `Japán` (címke): Japánban játszódó film. `japán` (kisbetűs): nemzetiség. A kettő nem ugyanaz.
- `szerelem` nem helyettesíti a `romantikus` műfajt.
- Mangából készült animéhez a `mangaadaptáció` való.
- Több részes animéhez a `sorozat`, a MAL típusa szerint pedig az `OVA`, `ONA` vagy `special` műfaj is kell.
- A tévesen felvett címkét a feltöltő 24 órán belül törölheti a szerkesztési nézetben. Az MCP ezt nem tudja.

## Stáb: kit vegyünk fel

- **Igen:** alkotó, rendező, zeneszerző, karaktertervező, operatőr, vágó, producer (az Animation Producer is), speciális effektusok.
- **Főanimátor:** a Chief Animation Director. Az Animation Director csak akkor, ha az egész műre szól, vagy ő a karaktertervező is.
- **Nem:** kulcsanimátor, köztes animátor és az egy-egy részen dolgozó animációs rendező. Sok, egyetlen munkával szereplő művészoldal jönne létre.
- A már felvitt animátorokat ne töröld.

## Szereplők

- MAL alapján, `Szerep (hang)` alakban, vezetéknévvel elöl. A köznevet magyarul és kisbetűvel írd (`Arisugawa anyja`).
- Akihez a MAL nem ad szinkronhangot, azt hagyd ki, és szólj róla. Kivétel a donghua (kínai anime): ott a szereplőknél és a stábnál a Bangumi
  (bangumi.tv, a MAL-lap külső linkjei közt) és az AniList is kötelező forrás. „Nincs forrás” csak akkor írható, ha mindhárom üres.
- Művészoldalról csak akkor írd, hogy üres, ha megnyitottad. A `snitt_fetch_artist` nem adja vissza a szerepeket és a munkákat.
- Üres szerep a `snitt_list_cast` listájában: a színész már fent van, csak a szerepneve hiányzik. Ne vedd fel újra, mert dupla lenne. A szerepnevet
  a `snitt_plan_edit_cast` és a `snitt_apply_edit_cast` írja be a meglévő sorra (`role`). Más sorában utána már nem javítható.
- Felvétel előtt keresd meg a nevet (`snitt_search_artists`). A Snitten tárolt névalak az irányadó.

## IMDb-azonosító

- Magán az IMDb-n keresd meg, akkor is, ha a MAL nem ad linket, és add át `imdb_id`-ként.
- Az IMDb egy sorozatcím alatt tartja az évadokat, így minden évad a sorozat azonosítóját kapja. Az egyrészes OVA vagy special ott gyakran a sorozat
  epizódja: ilyenkor az epizód saját azonosítója kell. Az IMDb epizódlistája: `https://www.imdb.com/title/<id>/episodes/?season=1`.
- A terv az adatlapon lévő IMDb-linkből veszi az azonosítót. Egyrészes műnél ez tévesen a sorozaté lehet, ezért ellenőrizd.
- A mező mentés után zárolódik, és csak hibajelzéssel javítható.

## Eredeti bemutató

- Ha üres, a `snitt_plan_repair` a MAL kezdődátumából tölti ki (`only: ["premiere"]`).
- Üresen hagyja, és megírja az okát, ha a dátum nem egyezik az adatlap évével vagy az 1. rész dátumával, vagy ha több MAL-link van az adatlapon.
  Ilyenkor nézd meg az AniDB-n, és add át `premiere`-ként (`ÉÉÉÉ-HH-NN`). Ha a terv ekkor is figyelmeztet, előbb kérdezd meg Balázst.
- A mező mentés után zárolódik, és csak hibajelzéssel javítható.

## Leírás

- Magyarul, röviden, a cselekmény elárulása, vélemény, díj és színésznév nélkül.
- Alá egy üres sor után a forrás, dőlt betűvel: `_(Forrás: MyAnimeList)_`

## Linkek

MAL, AniDB, AniList, Crunchyroll, Wikipédia, hivatalos oldal, IMDb. Az IMDb-nél lásd a fenti részt.

A MAL „Streaming Platforms” dobozából a javítás csak a Crunchyroll linkjét veszi fel magától. A többit (például Netflix, Prime Video, HBO Max) a terv
a `skipped_streaming_links` alatt sorolja fel, mert a MAL nem mondja meg, hogy a mű Magyarországon elérhető-e. Ilyen link is felvehető
(`snitt_plan_add_link`, `snitt_apply_link`), ha a mű ott Magyarországon biztosan nézhető, és a link a mű saját lapjára visz, nem a szolgáltató
főoldalára. Ha nem tudod ellenőrizni, hagyd ki, és szólj róla.

Ha a mű egy szolgáltatónál Magyarországon is nézhető, a Snitt streamingjelölését is add meg (`snitt_plan_add_streaming`).

## Trailerek

- `snitt_list_trailers` (mi van már fent), `snitt_plan_add_trailer`, `snitt_apply_trailer`. Csak YouTube-link vehető fel.
- A hang és a felirat nyelvét magyarul, kisbetűvel írd (`japán`, `angol`). Feliratot csak akkor adj meg, ha a videón tényleg van.
- A videót és a nyelveket ne találd ki. Ha nem tudod ellenőrizni, kérdezd meg Balázst.
- Törlés: `snitt_plan_delete_trailer`, `snitt_apply_delete_trailer`. Csak a saját feltöltés törölhető, és nem vonható vissza. Más hibás trailerénél
  hibajelzés kell.
- Az MCP trailert módosítani nem tud. Hibás nyelvnél töröld, és vedd fel újra.

## Amit csak a Snitt adminjai tudnak

Zárolt mező javítása, az évadok összekötése („Folytatások”) és a szereplők sorrendje. Ezekhez hibajelzés kell az adatlapról
(`https://snitt.hu/filmek/<slug>/hibak/uj`, művésznél `https://snitt.hu/muveszek/<slug>/hibak/uj`), forrással. A linket írd a szöveg fölé. Írd meg a szövegét,
de beküldeni csak Balázs jóváhagyásával szabad.

## Hivatalos súgó

- https://snitt.hu/sugo/filmadatlap
- https://snitt.hu/sugo/filmadatlap-muveszek
- https://snitt.hu/sugo/muveszek
- https://snitt.hu/sugo/alapok
- https://snitt.hu/sugo/cimkek
- https://snitt.hu/sugo/hibak-az-oldalon

Ha a súgó és ez a fájl eltér, a súgó az irányadó. Szólj, hogy ezt a fájlt frissíteni kell.
