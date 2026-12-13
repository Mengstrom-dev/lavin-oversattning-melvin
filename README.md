# Lavinbulletin Mont-Blanc på svenska 🏔️

En enkel webbsida som visar första sidan av Météo-Frances lavinbulletin (BERA/BRA)
för Mont-Blanc-massivet (Chamonix), översatt till svenska med svensk lavinterminologi.
Uppdateras automatiskt via GitHub Actions och visas på GitHub Pages.

**Inofficiell maskinöversättning.** Kontrollera alltid originalet från Météo-France.

## Så funkar det

```
GitHub Actions (3 ggr/dag)
  └─ fetch_bulletin.py
       ├─ hämtar token från portail-api.meteofrance.fr
       ├─ hämtar bulletinen (XML), originalet (PDF), bergsbilden och nederbördsdiagrammet
       ├─ översätter texterna rad för rad med Azure Translator (bara om bulletinen är ny),
       │  med ordlistan GLOSSARY så att t.ex. "plaque à vent" blir "vindflak"
       └─ sparar docs/data/latest.json och bilderna i docs/img/
  └─ committar ändringarna → GitHub Pages visar docs/index.html
```

## Kom igång

### 1. Ladda upp filerna
Öppna repot på github.com → tryck på tangenten `.` (punkt). Då öppnas en editor i webbläsaren.
Dra in *alla* filer och mappar från den uppackade mappen till filträdet till vänster, även den
dolda mappen `.github` (på Mac visar du dolda filer i Finder med `Cmd + Shift + .`).
Klicka på källkontroll-ikonen (tredje ikonen till vänster) → skriv ett meddelande → **Commit & Push**.

### 2. Lägg in nycklarna som secrets
**Settings → Secrets and variables → Actions → New repository secret**

| Name | Secret |
|---|---|
| `METEOFRANCE_APPLICATION_ID` | Koden efter `Authorization: Basic` i curl-kommandot på portail-api.meteofrance.fr |
| `AZURE_TRANSLATOR_KEY` | KEY 1 från Translator-resursen i Azure (*Nycklar och slutpunkt*) |
| `AZURE_TRANSLATOR_REGION` | Regionen, t.ex. `swedencentral` |

(Alternativ till Azure: `DEEPL_API_KEY`. Utan nyckel visas texterna på franska.)

### 3. Slå på GitHub Pages
**Settings → Pages → Source: Deploy from a branch → Branch: `main`, mapp: `/docs` → Save.**
Sidan hamnar på `https://DITTNAMN.github.io/REPONAMN/`.

### 4. Kör första hämtningen
**Actions → Hämta lavinbulletin → Run workflow.** Efter någon minut visar sidan dagens bulletin.
Spara den på mobilens hemskärm (Dela → *Lägg till på hemskärmen*).

## Underhåll
* **Om en körning misslyckas** mejlar GitHub dig. Felet syns också längst ner på sidan och under *Actions*.
* **Sommaruppehåll:** inga bulletiner ges ut ungefär juni–oktober; sidan visar då ett meddelande.
* **Schemat hålls igång:** varje körning sparar `docs/data/status.json`, så GitHub pausar inte schemat.
* **Förbättra översättningen:** lägg till fraser i `GLOSSARY` (franska → svenska) eller
  `SV_FIXES` (rättningar av svenska ord) överst i `fetch_bulletin.py`.
* **Byta massiv:** ändra `MASSIF_ID` överst i `fetch_bulletin.py` och rubriken i `docs/index.html`.

## Testa lokalt utan nycklar
```bash
pip install requests
python fetch_bulletin.py --offline tests/sample_bra.xml --force
cd docs && python -m http.server 8000   # öppna http://localhost:8000
```
Ladda inte upp `docs/data` och `docs/img` från ett lokalt test.

## Källa och licens
Data: Météo-France, *Bulletin d'estimation du risque d'avalanche*, öppna data under
[Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
Sidan har ingen koppling till Météo-France.
