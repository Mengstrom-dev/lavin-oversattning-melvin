#!/usr/bin/env python3
"""
Hämtar första sidan av Météo-Frances lavinbulletin (BERA/BRA) för Mont-Blanc,
översätter texterna till svenska och engelska och sparar dem i docs/ för GitHub Pages.
Ordlistor: ordlista.txt (svenska) och glossary_en.txt (engelska).

Miljövariabler (läggs som "secrets" i GitHub):
  METEOFRANCE_APPLICATION_ID  – Application ID från portail-api.meteofrance.fr
  AZURE_TRANSLATOR_KEY        – nyckel till Azure Translator (gratisnivå F0)
  AZURE_TRANSLATOR_REGION     – regionen i Azure, t.ex. swedencentral
  DEEPL_API_KEY               – alternativ om Azure-nyckel saknas

Lokalt test utan nät:  python fetch_bulletin.py --offline tests/sample_bra.xml --force
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

MASSIF_ID = 3            # 3 = Mont-Blanc
API_BASE = "https://public-api.meteofrance.fr/public/DPBRA/v1"
TOKEN_URL = "https://portail-api.meteofrance.fr/token"
TIMEOUT = 60

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
DATA = DOCS / "data"
IMG = DOCS / "img"

# Bilder från API:et som visas på första sidan
IMAGES = {"montagne-risques": "risk.png", "graphe-neige-fraiche": "nederbord.png"}

# ------------------------------------------------------------------
# Språk som bulletinen översätts till, och ordlistan för varje språk.
# Ordlistorna är vanliga textfiler: "fransk fras = term", en per rad.
LANGS = {
    "sv": {"azure": "sv", "deepl": "SV", "file": "ordlista.txt"},
    "en": {"azure": "en", "deepl": "EN-GB", "file": "glossary_en.txt"},
}


def _load_glossary(path: Path) -> dict:
    out = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                fr, term = (x.strip() for x in line.split("=", 1))
                if fr and term:
                    out.setdefault(fr.lower(), term)
    except FileNotFoundError:
        pass
    return out


def _compile(gloss: dict):
    if not gloss:
        return None
    alts = "|".join(re.escape(fr) for fr in sorted(gloss, key=len, reverse=True))
    # bara hela ord/fraser, så att t.ex. "regel" inte träffar inuti "regelée"
    return re.compile(rf"(?<!\w)(?:{alts})(?!\w)", re.IGNORECASE)


GLOSSARIES = {lang: _load_glossary(ROOT / cfg["file"]) for lang, cfg in LANGS.items()}
_GLOSS_RE = {lang: _compile(g) for lang, g in GLOSSARIES.items()}


def mark_glossary(text: str, lang: str = "sv") -> str:
    """Azure 'dynamic dictionary': tvingar fram våra termer i översättningen."""
    rx, gloss = _GLOSS_RE.get(lang), GLOSSARIES.get(lang, {})
    if rx is None:
        return text
    return rx.sub(lambda m: f'<mstrans:dictionary translation="{gloss[m.group(0).lower()]}">'
                            f'{m.group(0)}</mstrans:dictionary>', text)


# Sista putsningen på ord som maskinöversättning brukar välja fel.
FIXES = {
    "sv": [
        (r"\bvindplattor\b", "vindflak"), (r"\bvindplatta\b", "vindflak"),
        (r"\bvindskivor\b", "vindflak"), (r"\bvindskiva\b", "vindflak"),
        (r"\bplattorna\b", "flaken"), (r"\bplattor\b", "flak"),
        (r"\bsnöpackningen\b", "snötäcket"), (r"\bsnöpackning\b", "snötäcke"),
        (r"\bsnömanteln\b", "snötäcket"), (r"\bsnömantel\b", "snötäcke"),
        (r"\bspontana avgångar\b", "naturligt utlösta laviner"),
        (r"\bavgångar\b", "utlösningar"), (r"\bavgång\b", "utlösning"),
        (r"\bunder träning\b", "under bildning"), (r"\bi träning\b", "under bildning"),
        (r"\bfaregrad\b", "lavinfara"),
    ],
    "en": [
        (r"\bwind plates\b", "wind slabs"), (r"\bwind plate\b", "wind slab"),
        (r"\bwind boards\b", "wind slabs"), (r"\bwind board\b", "wind slab"),
        (r"\bsnow cover mantle\b", "snowpack"), (r"\bsnow mantle\b", "snowpack"),
        (r"\bspontaneous departures\b", "natural avalanches"),
        (r"\bdepartures\b", "releases"), (r"\bdeparture\b", "release"),
        (r"\bin training\b", "forming"), (r"\bunder training\b", "forming"),
        (r"\brisk index\b", "danger level"),
    ],
}


def polish(text: str, lang: str = "sv") -> str:
    for pat, rep in FIXES.get(lang, []):
        text = re.sub(pat, rep, text, flags=re.IGNORECASE)
    return text


# ---------------------------------------------------------------- API

def get_token(app_id: str) -> str:
    r = requests.post(TOKEN_URL, params={"grant_type": "client_credentials"},
                      headers={"Authorization": "Basic " + app_id}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["access_token"]


def api_get(session, path, **params):
    return session.get(f"{API_BASE}{path}", params={"id-massif": MASSIF_ID, **params}, timeout=TIMEOUT)


# ---------------------------------------------------------------- XML

def _txt(el) -> str:
    """Text med radbrytningar bevarade (bulletinens texter är radbaserade)."""
    if el is None:
        return ""
    raw = "".join(el.itertext()).replace("\r", "")
    lines = [" ".join(l.split()) for l in raw.split("\n")]
    out = "\n".join(lines).strip()
    return re.sub(r"\n{3,}", "\n\n", out)


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def parse_bra(xml_bytes: bytes) -> dict:
    root = ET.fromstring(xml_bytes)
    a = root.attrib
    out = {
        "massif": a.get("MASSIF", "MONT-BLANC"),
        "date_bulletin": a.get("DATEBULLETIN", ""),
        "date_validite": a.get("DATEVALIDITE", "") or _txt(root.find("DateValidite")),
        "amendement": a.get("AMENDEMENT", "false").lower() == "true",
        "risk": {}, "slopes": {}, "fr": {},
    }
    c = root.find("CARTOUCHERISQUE")
    if c is not None:
        r = c.find("RISQUE")
        if r is not None:
            ra = r.attrib
            out["risk"] = {
                "r1": _int(ra.get("RISQUE1")), "loc1": ra.get("LOC1", ""),
                "r2": _int(ra.get("RISQUE2")), "loc2": ra.get("LOC2", ""),
                "altitude": _int(ra.get("ALTITUDE")),
                "max": _int(ra.get("RISQUEMAXI")),
                "max_j2": _int(ra.get("RISQUEMAXIJ2")),
                "date_j2": ra.get("DATE_RISQUE_J2", ""),
            }
            out["fr"]["risk_comment"] = ra.get("COMMENTAIRE", "")
        p = c.find("PENTE")
        if p is not None:
            out["slopes"] = {k: p.attrib.get(k, "false").lower() == "true"
                             for k in ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]}
            out["fr"]["slopes_comment"] = p.attrib.get("COMMENTAIRE", "")
        out["fr"]["resume"] = _txt(c.find("RESUME"))
        out["fr"]["naturel"] = _txt(c.find("NATUREL"))
        out["fr"]["accidentel"] = _txt(c.find("ACCIDENTEL"))
        out["fr"]["avis"] = _txt(c.find("AVIS"))
        out["fr"]["trend_j2"] = _txt(c.find("CommentaireRisqueJ2"))
        out["risk"]["label_j2"] = _txt(c.find("RisqueJ2"))
    s = root.find("STABILITE")
    if s is not None:
        sat = s.find("SitAvalTyp")
        out["sat"] = [v for v in ([sat.attrib.get("SAT1"), sat.attrib.get("SAT2")] if sat is not None else []) if v]
        txt = _txt(s.find("TEXTE"))
        titre = _txt(s.find("TITRE"))
        if not titre and txt:           # titeln är första raden i TEXTE
            first, _, rest = txt.partition("\n")
            titre, txt = first, rest.strip()
        out["fr"]["titre"] = titre
        out["fr"]["stabilite"] = txt
    q = root.find("QUALITE")
    if q is not None:
        out["fr"]["qualite"] = _txt(q.find("TEXTE"))
    e = root.find("ENNEIGEMENT")
    if e is not None:
        out["snow"] = {"date": e.attrib.get("DATE", ""),
                       "limite_nord": _int(e.attrib.get("LimiteNord")),
                       "limite_sud": _int(e.attrib.get("LimiteSud")),
                       "levels": [{"alt": _int(n.attrib.get("ALTI")), "n": _int(n.attrib.get("N")),
                                   "s": _int(n.attrib.get("S"))} for n in e.findall("NIVEAU")]}
    nf = root.find("NEIGEFRAICHE")
    if nf is not None:
        out["new_snow"] = {"altitude": _int(nf.attrib.get("ALTITUDESS")),
                           "days": [{"date": n.attrib.get("DATE", ""), "min": _int(n.attrib.get("SS24Min")),
                                     "max": _int(n.attrib.get("SS24Max"))} for n in nf.findall("NEIGE24H")]}
    m = root.find("METEO")
    if m is not None:
        out["weather"] = {"alt1": _int(m.attrib.get("ALTITUDEVENT1")), "alt2": _int(m.attrib.get("ALTITUDEVENT2")),
                          "steps": [{"date": x.attrib.get("DATE", ""),
                                     "ff1": _int(x.attrib.get("FF1")), "dd1": x.attrib.get("DD1", ""),
                                     "ff2": _int(x.attrib.get("FF2")), "dd2": x.attrib.get("DD2", ""),
                                     "iso0": _int(x.attrib.get("ISO0")), "pn": _int(x.attrib.get("PLUIENEIGE")),
                                     "wx": _int(x.attrib.get("TEMPSSENSIBLE")),
                                     "mer": _int(x.attrib.get("MERNUAGES"))} for x in m.findall("ECHEANCE")]}
        out["fr"]["meteo"] = _txt(m.find("COMMENTAIRE"))
    out["fr"] = {k: v for k, v in out["fr"].items() if v}
    return out


# ---------------------------------------------------------------- översättning

def translate_azure(texts: dict, key: str, region: str, lang: str) -> dict:
    keys = list(texts)
    headers = {"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/json"}
    if region:
        headers["Ocp-Apim-Subscription-Region"] = region
    r = requests.post(
        "https://api.cognitive.microsofttranslator.com/translate",
        params={"api-version": "3.0", "from": "fr", "to": LANGS[lang]["azure"]},
        headers=headers, json=[{"Text": mark_glossary(texts[k], lang)} for k in keys], timeout=TIMEOUT)
    r.raise_for_status()
    return {k: t["translations"][0]["text"] for k, t in zip(keys, r.json())}


def translate_deepl(texts: dict, key: str, lang: str) -> dict:
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    keys = list(texts)
    gloss = "; ".join(f"{fr} = {t}" for fr, t in list(GLOSSARIES.get(lang, {}).items())[:80])
    ctx = ("Lavinbulletin för Mont-Blanc. Använd svensk lavinterminologi: " if lang == "sv"
           else "Avalanche bulletin for Mont Blanc. Use standard EAWS avalanche terminology: ")
    r = requests.post(
        f"https://{host}/v2/translate", headers={"Authorization": f"DeepL-Auth-Key {key}"},
        json={"text": [texts[k] for k in keys], "source_lang": "FR",
              "target_lang": LANGS[lang]["deepl"], "context": ctx + gloss},
        timeout=TIMEOUT)
    r.raise_for_status()
    return {k: t["text"] for k, t in zip(keys, r.json()["translations"])}


def translate(texts: dict, lang: str) -> dict:
    """Delar upp i rader, översätter alla rader i ett anrop och sätter ihop igen."""
    if not texts:
        return {}
    lines, index = {}, []
    for k, v in texts.items():
        for i, line in enumerate(v.split("\n")):
            if line.strip():
                lines[f"{k}|{i}"] = line
            index.append((k, i, line))
    tr = _translate_flat(lines, lang)
    if not tr:
        return {}
    out = {}
    for k, i, line in index:
        out.setdefault(k, []).append(tr.get(f"{k}|{i}", line) if line.strip() else "")
    return {k: "\n".join(v) for k, v in out.items()}


def _translate_flat(texts: dict, lang: str) -> dict:
    if not texts:
        return {}
    az = os.environ.get("AZURE_TRANSLATOR_KEY", "").strip()
    dl = os.environ.get("DEEPL_API_KEY", "").strip()
    if az:
        out = translate_azure(texts, az, os.environ.get("AZURE_TRANSLATOR_REGION", "").strip(), lang)
    elif dl:
        out = translate_deepl(texts, dl, lang)
    else:
        print("Ingen översättningsnyckel – visar franska texter.", file=sys.stderr)
        return {}
    return {k: polish(v, lang) for k, v in out.items()}


# ---------------------------------------------------------------- spara

def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", help="läs XML från fil i stället för API:et")
    ap.add_argument("--force", action="store_true", help="översätt även om bulletinen är oförändrad")
    args = ap.parse_args()
    # Manuell körning (Run workflow) översätter alltid om, t.ex. efter ändrad ordlista
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        args.force = True

    status = {"last_checked": now_iso(), "ok": False, "message": ""}
    previous = load_json(DATA / "latest.json")
    try:
        session = None
        if args.offline:
            xml = Path(args.offline).read_bytes()
        else:
            session = requests.Session()
            session.headers["Authorization"] = "Bearer " + get_token(os.environ["METEOFRANCE_APPLICATION_ID"].strip())
            r = api_get(session, "/massif/BRA", format="xml")
            if r.status_code in (204, 404) or not r.content.strip():
                status.update(ok=True, message="Ingen bulletin publicerad just nu (utanför säsong?).")
                return 0
            r.raise_for_status()
            xml = r.content

        b = parse_bra(xml)
        if (previous and not args.force and previous.get("date_bulletin") == b["date_bulletin"]
                and previous.get("amendement") == b["amendement"]
                and all(lang in previous for lang in LANGS)):
            status.update(ok=True, message="Bulletinen är oförändrad sedan förra kontrollen.")
            return 0

        for lang in LANGS:
            b[lang] = ({k: f"[{lang.upper()}] " + v for k, v in b["fr"].items()} if args.offline
                       else translate(b["fr"], lang))
        b["fetched"] = now_iso()
        b["images"] = {}
        IMG.mkdir(parents=True, exist_ok=True)
        if session is not None:
            for path, fname in IMAGES.items():
                ri = api_get(session, f"/massif/image/{path}")
                if ri.ok and ri.content:
                    (IMG / fname).write_bytes(ri.content)
                    b["images"][path] = f"img/{fname}"
            rp = api_get(session, "/massif/BRA", format="pdf")
            if rp.ok and rp.content[:4] == b"%PDF":
                (DOCS / "bulletin-original.pdf").write_bytes(rp.content)
                b["pdf"] = "bulletin-original.pdf"
        else:
            b["images"] = {p: f"img/{f}" for p, f in IMAGES.items() if (IMG / f).exists()}

        write_json(DATA / "latest.json", b)
        status.update(ok=True, message="Ny bulletin hämtad och översatt.")
        return 0
    except Exception as ex:  # noqa: BLE001
        status.update(ok=False, message=f"Fel: {ex}")
        print(status["message"], file=sys.stderr)
        return 1
    finally:
        write_json(DATA / "status.json", status)
        if status["message"] and status["ok"]:
            print(status["message"])


if __name__ == "__main__":
    sys.exit(main())
