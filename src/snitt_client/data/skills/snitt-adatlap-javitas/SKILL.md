---
name: "snitt-adatlap-javitas"
description: "snitt.hu adatlap szokásos javítása (link, streaming, szereplők, stáb, epizódok, trailer, plakát) a saját snitt MCP-vel, kötelező önellenőrzéssel a végén."
---

# snitt.hu adatlap – szokásos javítás

Akkor használd, ha a felhasználó egy snitt.hu adatlapot küld (`https://snitt.hu/filmek/<slug>`), és javítást, ellenőrzést vagy „mi a helyzet vele?” választ kér.

Válaszolj magyarul, tegező, közvetlen hangnemben. Az eszközök a snitt, a mal, az anilist, az anidb és a crunchyroll MCP-szerverből jönnek; a nevük előtagja kliensenként más. Ha nem érhetők el, mondd meg a felhasználónak, és ne próbálj kerülőutat.

## Alapszabály: semmit nem állítok ellenőrzés nélkül

- **Hiány vagy hiba.** Csak akkor mondd, hogy valami hiányzik vagy hibás, ha ugyanebben a körben lefuttattad rá a megfelelő `list_*` vagy `fetch_*` lekérdezést, és az eredmény ezt mutatja.
  - Plakát → `snitt_list_posters`. A `plan_poster` `apply_allowed` mezője NEM azt jelenti, hogy nincs plakát.
  - Trailer → `snitt_list_trailers`.
  - Epizód → `snitt_list_episodes`, ez a címeket és a dátumot is megmutatja. Hogy egy mező szerkeszthető-e, azt a `snitt_fetch_episode` dönti el: az `editable_keys` szerkeszthető, a `hibajavitas_keys` zárolt.
  - Szereplők → `snitt_list_cast`. Stáb → `snitt_list_crew`. Linkek → `snitt_list_links`. Streaming → `snitt_list_streaming`.
- **Forrás.** Szereplőt, szerepnevet, nyelvet, főszereplőt vagy streaming-szolgáltatót soha ne tippelj vagy következtess ki. Csak forrásból dolgozz, és ha nincs forrás, kérdezz.
- **Ellentmondás.** Ha a felhasználó azt írja, hogy a weben mást lát, mint amit mondtál, előbb ellenőrizd újra eszközzel, csak utána válaszolj.

## 0. Azonosítás

1. Futtasd a `snitt_fetch_sheet` lekérdezést: cím, eredeti cím, év, típus.
2. Keresd meg a MAL-bejegyzést (`mal-search_anime`). A MAL-azonosítót csak akkor használd, ha a cím, az év és az évad egyezik az adatlappal. Folytatásnál nézd meg, hogy tényleg a megfelelő évad-e.
3. Nem animénél nincs MAL, AniDB és AniList.
4. **Döntsd el, ázsiai-e az adatlap**, és a tervben írd is ki („Ázsiai: igen/nem”). Ázsiai az a mű, amelynek eredeti nyelve japán, koreai, kínai, tajvani, thai stb. Ide tartozik minden anime és donghua is. Ha nem egyértelmű, kérdezz.
   - A **[ÁZSIAI]** jelölésű szabályokat CSAK ázsiai adatlapon alkalmazd (súgó: https://snitt.hu/sugo-oldalak/mire-figyeljek-azsiai-filmek-feltoltesekor).
   - Nem ázsiai adatlapon az általános snitt-súgó érvényes (https://snitt.hu/sugo/filmadatlap). Az ázsiai szabályokat ott ne alkalmazd.
5. **Források típus szerint:**
   - Anime: MAL (plusz AniDB, AniList, Crunchyroll).
   - Donghua (kínai anime): MAL, Bangumi és AniList, a szereplőknél és a stábnál mindhárom kötelező (4. és 5. pont). Plusz AniDB, Crunchyroll.
   - [ÁZSIAI] élőszereplős: MyDramaList, DramaWiki, AsianWiki. Az IMDb itt NEM forrás, linkként viszont felvehető.
   - Nem ázsiai: IMDb, Wikipedia, hivatalos forrás.

## 1. Linkek

A teljes linkkészlet, ami elérhető:

- MAL
- AniDB
- AniList
- Crunchyroll, ha van
- bármely streaming-szolgáltató, ahol a mű Magyarországon biztosan elérhető; a mű saját lapja kell, ne a szolgáltató főoldala
- Wikipedia
- a hivatalos oldal
- IMDb

Rövid címeket használj: „MyAnimeList”/„MAL” helyett a meglévő mintát kövesd, és írd így: „AniList”, „Wikipedia”, „Official Site”, „IMDb”, „Crunchyroll”. Előtte futtasd a `snitt_list_links` lekérdezést, és ne vegyél fel duplikátumot. A link címe csak a saját linknél és csak röviddel a létrehozás után szerkeszthető.

## 2. Streaming

A szolgáltatót csak akkor vedd fel, ha biztosan ő forgalmazza Magyarországon (Crunchyroll keresés vagy hivatalos forrás alapján). Az `apply_repair` és az `apply_streaming` esetén service_id-vel dolgozz. Ismert azonosítók: Crunchyroll=12, Amazon Prime=1, Netflix=3.

## 3. Alapadatok, műfaj, címke, leírás

- **Eredeti bemutató.** Ha üres, töltsd ki az MCP-vel. Az eszköz leírásából nézd meg, melyik lépés és paraméter való erre. Forrás: a MAL „aired” mezője vagy az AniDB 1. részének dátuma. Csak akkor kérj hibajelentést, ha a mező már ki van töltve és zárolt.
- **IMDb-azonosító mező.** Ha az IMDb az egész sorozatot egy bejegyzésként tartja nyilván, minden évad adatlapja ugyanazt az azonosítót kapja. A Snitt ezt elfogadja (például a Shingeki no Kyojin évadai), a súgó pedig nem tiltja. Egyrészes OVA-nál vagy specialnál az epizód saját azonosítója kell.

- **Címmezők [ÁZSIAI].** Csak ellenőrizd őket. Ha zárolt mezőben eltérést látsz, a tervben javasolj hibajavítást.
  - Cím mező: az eredeti cím átírása (pl. Shingeki no Kyojin), NEM az angol fordítás. Ha nincs átírás (főleg thai filmeknél), akkor a kiemelt angol cím. Ha az eredeti cím is angol, akkor az angol cím, átírás nélkül.
  - Angol cím mező: a források összes angol változata, hogy mind kereshető legyen. Animénél ez a MAL angol címe és angol szinonimái.
  - Eredeti cím mező: az eredeti írásrendszerben, pl. `放开那个女巫`. Az átírás csak akkor kerül mellé zárójelben, ha a cím mezőben nem szerepel: `ニルスのふしぎな旅 (Nils no Fushigi na Tabi)`. Ha az eredeti cím angol, nem kell átírás.
- **Címmezők, nem ázsiai adatlap.** Az eredeti cím az eredeti nyelvű cím, ahogy a forrás közli. Átírást és zárójelet ne tegyél mellé. Kivétel a nem latin írású cím (pl. orosz, görög, arab): ha a filmnek van magyar címe, az eredeti cím után zárójelben az átírás is kell; ha nincs, az átírás a cím mezőbe kerül, az eredeti cím mezőbe pedig csak az eredeti írású cím.
- A műfajt és a címkét a `resolve_genre` / `resolve_tag` alapján add meg. Csak létező címkét használj.
- Ha nincs magyar leírás, írj egy rövidet, spoilermentesen.

## 4. Szereplők (MAL alapján)

1. Futtasd a `snitt_list_cast` lekérdezést. Ez az üres szerepű sorokat is visszaadja.
2. A meglévő sorokat ne vedd fel újra. Üres szerepet csak `apply_edit_cast`-tal tölts ki.
3. Felvétel előtt minden új névre futtasd a `snitt_search_artists` keresést (lásd: **Névkeresés** lent). Ha két azonos nevű művészoldal van, KIHAGYOD, és a végén jelzed.
4. A szerepnév formája: `<karakternév> (hang)` szinkronszerepnél.
   - A karakternév sorrendje kövesse az adatlapon már meglévő mintát.
   - Ha nincs minta, kérdezz rá.
   - Ha a művész már létezik, a snitten tárolt név az irányadó.
   - Új művész névsorrendje: [ÁZSIAI] japán, koreai, kínai és tajvani névnél vezetéknév elöl. Thai névnél becenév, keresztnév, vezetéknév. Nem ázsiai névnél a forrás szerinti szokásos sorrend (nyugati névnél keresztnév elöl).
5. **Donghua (kínai anime):** a MAL mellett a Bangumi és az AniList is kötelező forrás.
   - A Bangumi (`https://bangumi.tv/subject/<id>`) linkje a MAL-lap külső linkjei közt van. A `bilibili.com/bangumi` link nem ez, hanem egy streamingoldal.
   - Ha a MAL-on nincs szinkronhang, vagy csak néhány szereplőnél van, a hiányzókat a Bangumi és az AniList alapján pótold. A tervben írd oda, melyik név honnan van.
   - „Nincs forrás” csak akkor írható, ha mindhármat megnézted, és mindhárom üres. Ha valamelyiket nem tudtad megnyitni, azt írd, ne azt, hogy nincs forrás.
6. **Művészoldal:** csak akkor írd, hogy üres, vagy hogy nincs rajta szerep vagy munka, ha magát az oldalt (`https://snitt.hu/muveszek/<slug>`) megnyitottad. A `snitt_fetch_artist` nem adja vissza a szerepeket és a munkákat, ezért abból ez nem derül ki. A stábtagokra is ez érvényes.

### Névkeresés (szereplőnél és stábnál is)

1. Keress a teljes névre. Ha nincs találat, keress a vezetéknévre is.
2. [ÁZSIAI] Ha van ismert beceneve vagy művészneve, arra is keress. Ha van találat, de az átírása eltér a forrásétól, NE hozz létre új névváltozatot. Hagyd ki, és a zárójelentésben jelöld hibajelzésre (a művész adatlapjáról kell beküldeni).
3. [ÁZSIAI] Ha a névnek van közismert magyar alakja (pl. Kuroszava Akira), úgy vidd fel.
4. Új művészoldal csak akkor jöhet létre, ha az 1–3. lépés egyike sem talált semmit. A tervben írd ki, kire kerestél és mire.

## 5. Stáb (MAL alapján)

1. Futtasd a `snitt_list_crew` lekérdezést.
2. A munkakört a fix listából válaszd (alkotó, rendező, zeneszerző, karaktertervező, főanimátor, operatőr, vágó, producer, executive producer, speciális effektusok stb.). A MAL-ról való leképezés szabályai az eszköz leírásában vannak.
3. Felvétel előtt végezd el a **Névkeresést** (4. pont alatt).
   - Ha a név nem egyértelmű, vagy a meglévő oldal valószínűleg más személyé, KIHAGYOD.
   - Rosszul választott művészt nem lehet törölni, ezért kétség esetén inkább hagyd ki.
4. Ha a stábban cég szerepel személyként (pl. „Nichion”), azt hibajelentésre jelöld.
5. **Donghua (kínai anime):** itt is kötelező a MAL mellett a Bangumi és az AniList (hol vannak: 4. pont). Ha a MAL stáblistája hiányos, ezekből egészítsd ki. „Nincs forrás” csak akkor írható, ha mindhárom üres.
6. Művészoldalról itt is csak akkor írd, hogy üres, ha magát az oldalt megnyitottad (4. pont).
7. Ha 502-es vagy más szerverhiba jön, futtasd újra a `list_crew` lekérdezést, és csak a ténylegesen hiányzókat küldd be újra, egyenként.

## 6. Epizódok

- Ellenőrizd a darabszámot, a címeket és a dátumokat a `list_episodes` alapján.
- **Eredeti cím és adásdátum.** Ha üres, töltsd ki az `apply_update_episode` eszközzel.
  - Forrás az AniDB (`anidb_lookup_episode` aid + epno szerint; különkiadásnál például S1).
  - Formátum [ÁZSIAI]: `日本語 (Romaji)`. Az epizód „cím” mezője a magyar cím, ezért az átírás mindig zárójelbe kerül. Ha az eredeti cím angol, nincs átírás. Ha a romaji láthatóan nem egyezik a kanjival (például 少女 → shoujo, de az AniDB „Shounen”-t ír), javítsd, és szólj róla.
  - Nem ázsiai sorozatnál az eredeti nyelvű cím kerül a mezőbe. Nem latin írású címnél, ha az epizódnak van magyar címe, zárójelben az átírás is kell: `Матрица (Matritsa)`.
  - A dátumot UTC szerint számold át az AniDB időbélyegéből.
- Az üres angol címet kitöltheted (`apply_update_episode`) Crunchyroll vagy MAL alapján.
- Az eredeti cím formája [ÁZSIAI]: `日本語 (Romaji)`, pl. `鑑定士は不遇職 (Kanteishi wa Fuguushoku)`. A snitt súgója és az admin (Gwener) is így kéri; a MAL-os fordított sorrendet ne vedd át. A régebben `Romaji (日本語)` formában kitöltött lapokat nem kell beküldeni javításra, csak ha a felhasználó kéri. A romajit vesd össze a kanjival/kanával (AniDB-hibák előfordulnak).
- **Spec jelölő:** az `apply_update_episode` a nem kért mezőket változatlanul hagyja. Ha mentés után mégis változott valamelyik, `ok: false` a válasz, és az `unrequested_changes` megmondja, melyik. Ilyenkor szólj, és ne ments újra.
- A kitöltött mezők zárolódnak, utólag csak kézi hibajavítással módosíthatók, ezért beküldés előtt ellenőrizd az értéket karakterre.
- A zárolt mezőket (`hibajavitas_keys`) és a duplikált (recap) részeket hibajelentésre jelöld. A hibás eredeti címet epizódonként kell jelenteni, az epizód saját „Eredeti cím” javítása linkjén, és a helyes értéket forrással együtt kell megadni.

## 7. Trailer és plakát (alap, mindig nézd meg)

- **Trailer.** Csak hivatalos YouTube-videót vegyél fel.
  - A hangot és a feliratot NE tippeld meg, kérdezd meg a felhasználót, mert a YouTube-ot nem tudod megnézni.
  - Ha a válaszában nem említ feliratot, felirat nélkül veszed fel, és ezt jelzed.
  - A trailer utólag nem szerkeszthető.
- **Plakát.** Előbb futtasd a `snitt_list_posters` lekérdezést. Ha van plakát, nem kell másik.
  - Ha nincs, az `apply_poster` eszköznek elég egy kép-URL (`image_url`, csak https) vagy a `mal_id`: utóbbinál a MAL nagy méretű képét tölti fel. Helyi fájl (`image_file`) is megadható. A kép JPG, PNG vagy WEBP lehet, legfeljebb 5 MB.
  - Előbb futtasd a `snitt_plan_poster` lekérdezést: a `chosen` mutatja, melyik kép menne fel. A linkjét tedd a tervbe, hogy a felhasználó megnézhesse, és csak a jóváhagyása után töltsd fel.
  - Az eszköz nem tudja, hivatalos-e a plakát. Ha a kép nem az (lásd a 11. részt), vagy nem ehhez az évadhoz való, kérj másikat.

## 8. Hibajelentések (admin: Gwener)

- Előbb ellenőrizd, hogy a mező nem szerkeszthető-e közvetlenül, mert az üres mezők általában szerkeszthetők. Hibajelentés csak zárolt vagy más felhasználó által felvitt adatra kell.
- **Hibajavítás ≠ hibajelentés.**
  - **Hibajavítás** (pl. epizód zárolt mezője): az admin csak jóváhagyja, a rendszer automatikusan átírja. A javítandó mezőbe (pl. „Eredeti cím (itt javítandó)”) a **HELYES, végleges érték** kerül, pontosan úgy, ahogy az adatlapon meg kell jelennie. A „Megjegyzés a javításhoz” mezőbe csak a rövid indoklás vagy forrás kerül (nem kötelező). Soha ne a rossz értéket írd a mezőbe, és ne a megjegyzésbe a jót.
  - Hibajavítás szövegének formája: `Mező: <helyes érték>` és külön sorban `Megjegyzés: <forrás/indoklás>`, epizódonként a javítás linkjével.
  - **Hibajelentés**: kézzel dolgozzák fel, szabad szöveg.
- **Beküldési link.** Minden hibajelentés szövege fölé írd oda, hol lehet beküldeni:
  - film vagy sorozat: `https://snitt.hu/filmek/<slug>/hibak/uj`
  - művész: `https://snitt.hu/muveszek/<slug>/hibak/uj`
- **Forrás.** A hibajelentés szövegében mindig legyen forrás, lehetőleg linkkel, mert az űrlap minden esetben kéri. Ha nincs forrásod, ne találj ki: jelezd a felhasználónak, hogy hiányzik.
- Minden problémáról külön jelentést írj.
- Tegező hangnemben, tényeket közölj, ne utasítsd az admint.
- A javaslatot ebben a stílusban írd: „Szerintem akkor a jelenlegi X-et lenne érdemes megtartani és átnevezni Y-ra, és akkor a születésnap megmarad.”
- Művészösszevonásnál add meg mindkét snitt-oldalt és a MAL person linket.

## 9. ÖNELLENŐRZÉS (kötelező, a zárójelentés előtt)

A zárójelentést NEM írhatod emlékezetből. A végén az alábbiakat ebben a sorrendben FRISSEN lefuttatod:

1. `snitt_verify_sheet`, ha elérhető, plusz `snitt_list_links`, `snitt_list_streaming`, `snitt_list_cast`, `snitt_list_crew`, `snitt_list_trailers`, `snitt_list_posters`, és az érintett epizódokra `snitt_fetch_episode`.
2. Minden módosításnál nézd meg a friss eredményben, hogy tényleg ott van-e: név, szerep, munkakör, nyelv.
3. **Duplikátumok:** ugyanaz a név és ugyanaz a szerep vagy munkakör kétszer → jelezd, vagy ha a saját sorod, töröld a duplikátumot.
4. **Darabszám:** a hozzáadott sorokat a friss listából számold meg, ne a hívások számából.
5. **Új művészoldalak:** csak azt nevezd újnak, akiről a `snitt_search_artists` a felvétel ELŐTT nem talált oldalt. Ha nem tudod biztosan, ne állítsd.
6. **Kihagyások:** minden kihagyott elemhez legyen meg az ok.
7. **Állítások:** minden „hiányzik”, „hibás” vagy „nincs” állítás mögött legyen friss eszközkimenet. Ha nincs, töröld az állítást a jelentésből.
8. **Szöveg:** olvasd át a jelentést, nincs-e benne félbemaradt vagy értelmetlen mondat, és egyeznek-e a számok a felsorolással.
9. **Epizódok:** minden kitöltött epizódnál a friss `list_episodes` alapján nézd meg:
   - az eredeti cím a lap típusának megfelelő formában van-e (ázsiainál `日本語 (Romaji)`, nem ázsiainál átírás csak nem latin írású cím mellett);
   - a romaji egyezik-e a kanjival/kanával;
   - a dátum stimmel-e;
   - a rész nem lett-e „spec”.

   **Ázsiai/nem ázsiai:** nézd át, hogy [ÁZSIAI] szabályt csak ázsiai lapon alkalmaztál-e, nem ázsiain pedig egyiket sem.
10. **Hibajelentések:** mindegyik fölött ott van-e a beküldési link a helyes sluggal, és van-e a szövegében forrás.
    **Hibajavítás-szövegek:** ha írtál ilyet, ellenőrizd, hogy a mezőbe szánt érték a helyes, végleges érték-e, és a megjegyzésben csak forrás/indoklás van-e.
11. **Kétség:** ha bármelyik ponton bizonytalan vagy, ne írd a jelentésbe „kész”-ként; jelezd nyitott kérdésként.

## 10. Zárójelentés formája

Rövid, tagolt összefoglaló magyarul:

- **Elvégezve:** linkek, streaming, szereplők (darabszám), stáb (darabszám), epizódok, trailer, plakát.
- **Kihagyva:** elemek okkal.
- **Hibajelentést igényel:** külön pontokban, mindegyiknél a beküldési linkkel (8. pont). Ha kéri, megírod a szöveget.
- **Rád vár:** például trailer nyelve vagy a plakát jóváhagyása.

A végén egy sor: „Önellenőrzés: friss lekérdezésekkel egyeztetve, eltérés nincs”. Vagy ha van eltérés, sorold fel.

## 11. A súgó további szabályai

Forrás: a https://snitt.hu/sugo/ alatt a `filmadatlap`, `filmadatlap-muveszek`, `muveszek`, `cimkek`, `hibak-az-oldalon` és `alapok` oldal (átnézve:
2026-12-31). Ha ez a leírás és a súgó eltér, a súgó az irányadó; szólj, hogy ezt frissíteni kell.

### Adatlap

- **Külön adatlap:** animénél és más ázsiai sorozatnál évadonként. Minden más sorozat egyetlen adatlapon van. Vágatlan vagy bővített változatnak nem jár külön lap.
- **Nem való adatlapra:** videóklip, videójáték, reklám, tanfolyam, podcast, pornográf film.
- **Létrehozás előtt** több címváltozatra és a főszereplők lapjain is keress. Meg nem jelent film akkor vihető fel, ha az éve ismert; ázsiai mű csak teljes dátumú, biztos bemutatóval.
- **Cím:** a magyar cím, ha van, különben az eredeti (ázsiainál az átírása). Sorszám pont nélkül: `Shrek 2`. A további magyar címek az „Egyéb magyar cím” mezőbe kerülnek.
- **Angol cím és eredeti cím:** maradjon üres, ha megegyezik egy már kitöltött címmezővel.
- **Eredeti bemutató:** az első nyilvános vetítés, a fesztivál is számít.
- **Korhatár:** a magyar besorolás, ennek hiányában a gyártó országé. Harmadik országét (például egy japán mű amerikai besorolását) ne add meg. Korhatár nélküli: `0`. Ha nem tudod, maradjon üres.
- **Gyártó:** vesszővel elválasztva. A néven belüli vessző elé fordított perjel kell: `Példa Stúdió\, Inc.`
- **Leírás:** csak magyarul, a cselekmény elárulása, vélemény, díj és színésznév nélkül. Alatta egy üres sor után, dőlten a forrás.
- **Epizód:** csak megjelent, vagy pontos dátummal bejelentett rész. Az egyszerre leadott két részt külön vidd fel. Nem ázsiai külföldi sorozatnál az eredeti vágás szerinti részek kellenek.
- **Plakát:** hivatalos plakát vagy a DVD-borító eleje. Ha nincs, a film címét mutató képkocka, más pillanatkép nem.
- **Linkek:** más oldalak adatlapjai, kritika, könyv, törvényes online elérhetőség. Könyvnél a moly.hu lapja, magyar kiadás esetén csak azé.
- **Streaming:** az a szolgáltató, amelynek a magyar platformján a mű elérhető.
- **Kapcsolódó művek:** a feldolgozást a régebbi mű lapjáról kell hozzáadni. Az azonos könyvből készült film nem feldolgozás, hanem azonos könyvalap. A folytatásokat csak az adminok kötik össze, hibajelzésre.

### Szereplők és stáb

- **Szerepnév:** a köznév kisbetűs és magyar (`buszsofőr`, `apa`). Aki önmagát játssza: `önmaga`; a mesélő: `narrátor`. Több szerep közé `/` kerül, a szereplő további nevei zárójelbe: `Töki (Gary Unwin, Galahad)`. Archív felvételnél a szerep mögé: `(archív felvétel)`.
- **Szinkronizált film:** a magyar szinkronban használt nevek kellenek.
- **Rajzfilm:** szereplőként az eredeti hang kerül fel `(hang)` jelzéssel, a magyar szinkron a szinkronhang mezőbe. Magyar rajzfilmnél a szinkronhang üres. A szinkronhangok ajánlott forrása az ISzDb.
- **Statiszta** nem kell, csak ha érdekesség (például híres színész). Állatszínész és együttes felvihető, ha a stáblistában szerepel.
- **Névsorrend:** vezetéknév elöl magyar, kínai, japán, koreai, szingapúri, tajvani és vietnámi művésznél. Másnál a szokásos nyugati sorrend, a thai névre a 4. rész szabálya érvényes.
- **Névalak:** mindig latin betűs; az elterjedt magyar átirat az első, ennek hiányában az angol. Koreai művésznél a DramaWiki a mérvadó, a név mezőbe a művésznév kerül.
- **Azonos nevűek:** a puszta névvel megadott művész mindig az első számú lapra mutat, ezért ilyenkor név szerint ne vedd fel.
- **Író, forgatókönyvíró, alkotó:** az író a könyv vagy a történet szerzője, a forgatókönyvíró a forgatókönyvé, az alkotó a sorozat alapjait kitaláló ember. Külön író híján a forgatókönyvírót ne írd be mindkét helyre.
- **Sorrend:** hibajelzéssel kérhető. Amerikai filmnél az IMDb, animénél az Anime News Network sorrendje az alap; az utóbbi névátírását ne vedd át.

### Címkék

- Az való fel, amivel két-három szóban leírnád a filmet. Ami csak mellékesen fordul elő benne, vagy lelövi a végét, az nem.
- Bizonytalan jelentésnél olvasd el a címke leírását. A rossz címkét a feltöltője 24 órán belül törölheti, utána hibajelzés kell.
- Új címke a Snittnek írt üzenetben kérhető. Szinonimát és szubjektív címkét (`unalmas`) ne kérj.

### Hibák

- **Hibajavítás** a mező melletti linken: cím, angol és eredeti cím, év, leírás, gyártó, korhatár, IMDb- és Port.hu-link, hossz, bemutatók; művésznél a név, a linkek, a nem, a születési és halálozási adatok, a nemzetiség és az életrajz.
- **Hibajelzés** minden másra: címke, plakát, trailer, portré, szereplő, stáb. Rossz szereplőnél vagy stábtagnál előbb vidd fel a jót, és a jelzésben írd meg, melyiket kell törölni.
- **Az oldal működési hibája** üzenetben megy a Snittnek. Teljes évad áthelyezése vagy átszámozása a fejlesztőhöz kerül.

### Szövegek

- Dőlt: `_szöveg_`. Áthúzott: `~~szöveg~~`. Bekezdésenként külön kell formázni.
- Spoiler karcban, értékelésben és hozzászólásban: `{{szöveg}}` vagy `[spoiler]szöveg[/spoiler]`.
- Link filmre vagy művészre: `[[https://snitt.hu/filmek/<slug>|szöveg]]`. Azonos nevű művésznél csak a teljes cím jó.
