"""Collecte quotidienne de la veille « Mission M2 » (lancée chaque matin par GitHub Actions).

1. PubMed : articles ajoutés ces 30 derniers jours, avec au moins une équipe en France, pour chaque thème.
2. OpenAlex : la même recherche (articles d'institutions françaises), pour compléter PubMed.
3. Résumé d'une phrase en français pour chaque nouvel article (Gemini, si le secret GEMINI_API_KEY existe ;
   sinon l'étape est sautée). Seules les données publiques de l'article sont envoyées.
4. Écrit site/data/publications.json, que le site lit.

Aucune donnée personnelle n'est collectée ni enregistrée ici : le suivi, les favoris, le profil et le CV
restent dans le navigateur de la personne qui utilise le site.

Lancement local :  python collecter.py        (Python 3.10+, aucune bibliothèque à installer)
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parent
SORTIE = RACINE / "site" / "data" / "publications.json"
JOURS = 30            # fenêtre de collecte
GARDER_JOURS = 120    # durée de conservation dans le fichier
MAX_PAR_THEME = 40
CONTACT = "envol-m2@users.noreply.github.com"   # demandé poliment par NCBI et OpenAlex

THEMES = [
    {"id": "hemo", "nom": "Hémostase / thrombose",
     "pubmed": "(thrombosis OR hemostasis OR platelets OR anticoagulant)",
     "openalex": "thrombosis OR hemostasis OR platelets OR anticoagulant"},
    {"id": "athero", "nom": "Athérosclérose / vasculaire",
     "pubmed": '(atherosclerosis OR "vascular inflammation" OR "endothelial dysfunction")',
     "openalex": 'atherosclerosis OR "vascular inflammation" OR "endothelial dysfunction"'},
    {"id": "immuno", "nom": "Immunothérapie des cancers",
     "pubmed": '(cancer AND (immunotherapy OR "CAR-T" OR "immune checkpoint"))',
     "openalex": 'cancer AND (immunotherapy OR "CAR-T" OR "immune checkpoint")'},
    {"id": "onco", "nom": "Pharmacologie anticancéreuse",
     "pubmed": '(cancer AND ("drug resistance" OR pharmacokinetics OR "targeted therapy"))',
     "openalex": 'cancer AND ("drug resistance" OR pharmacokinetics OR "targeted therapy")'},
    {"id": "bio", "nom": "Biothérapies en immunologie",
     "pubmed": '((biotherapy OR "monoclonal antibody" OR "therapeutic antibodies" OR "cell therapy" OR "CAR-T" OR "regulatory T cells") '
               'AND (immunology OR autoimmune OR inflammation OR "immune response" OR transplantation))',
     "openalex": '(biotherapy OR "monoclonal antibody" OR "cell therapy" OR "CAR-T" OR "regulatory T cells") '
                 'AND (autoimmune OR inflammation OR "immune response" OR transplantation)'},
]

MOIS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def http(url, data=None, headers=None, essais=3):
    for k in range(essais):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "envol-m2 (" + CONTACT + ")", **(headers or {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:  # réseau ou limite de débit : on attend et on réessaie
            if k == essais - 1:
                raise
            print(f"    nouvel essai après erreur : {e}")
            time.sleep(3 * (k + 1))


# ------------------------------------------------------------------ PubMed
def texte(el):
    return "".join(el.itertext()).strip() if el is not None else ""


def date_pubmed(art):
    for chemin in ("Article/ArticleDate", "Article/Journal/JournalIssue/PubDate"):
        d = art.find("MedlineCitation/" + chemin)
        if d is not None and d.findtext("Year"):
            m = d.findtext("Month") or "1"
            m = MOIS.get(m[:3], None) or (int(m) if m.isdigit() else 1)
            j = d.findtext("Day") or "1"
            return {"year": d.findtext("Year"), "month": str(m), "day": j if j.isdigit() else "1"}
    return {}


def lire_pubmed_xml(xml):
    out = []
    for a in ET.fromstring(xml).findall("PubmedArticle"):
        cit = a.find("MedlineCitation")
        art = cit.find("Article")
        doi = ""
        for i in a.findall("PubmedData/ArticleIdList/ArticleId"):
            if i.get("IdType") == "doi":
                doi = (i.text or "").strip()
        auteurs = []
        for au in art.findall("AuthorList/Author"):
            if au.findtext("LastName") is None and au.findtext("CollectiveName"):
                continue
            auteurs.append({"last_name": au.findtext("LastName") or "", "fore_name": au.findtext("ForeName") or "",
                            "affiliations": [texte(x) for x in au.findall("AffiliationInfo/Affiliation")]})
        out.append({
            "identifiers": {"pmid": cit.findtext("PMID"), "doi": doi},
            "title": texte(art.find("ArticleTitle")),
            "abstract": " ".join(texte(x) for x in art.findall("Abstract/AbstractText"))[:1500],
            "journal": {"iso_abbreviation": art.findtext("Journal/ISOAbbreviation") or "", "title": art.findtext("Journal/Title") or ""},
            "publication_date": date_pubmed(a),
            "authors": auteurs,
            "source": "PubMed",
        })
    return out


def pubmed(theme):
    terme = f"{theme['pubmed']} AND France[Affiliation]"
    q = urllib.parse.urlencode({"db": "pubmed", "term": terme, "retmode": "json", "retmax": MAX_PAR_THEME, "sort": "pub_date",
                                "datetype": "edat", "reldate": JOURS, "tool": "envol-m2", "email": CONTACT})
    ids = json.loads(http("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + q))["esearchresult"]["idlist"]
    time.sleep(0.5)
    if not ids:
        return []
    q = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(ids), "retmode": "xml", "tool": "envol-m2", "email": CONTACT})
    arts = lire_pubmed_xml(http("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?" + q))
    time.sleep(0.5)
    return arts


# ------------------------------------------------------------------ OpenAlex
def resume_openalex(inv):
    if not inv:
        return ""
    mots = sorted((p, m) for m, ps in inv.items() for p in ps)
    return " ".join(m for _, m in mots)[:1500]


def lire_openalex(w):
    auts = w.get("authorships") or []
    auteurs = []
    for a in auts:
        nom = (a.get("author") or {}).get("display_name") or ""
        parts = nom.rsplit(" ", 1)
        affs = a.get("raw_affiliation_strings") or [i.get("display_name", "") for i in a.get("institutions") or []]
        auteurs.append({"last_name": parts[-1] if parts else "", "fore_name": parts[0] if len(parts) > 1 else "", "affiliations": affs})
    d = (w.get("publication_date") or "").split("-")
    src = ((w.get("primary_location") or {}).get("source") or {})
    pmid = ((w.get("ids") or {}).get("pmid") or "").rsplit("/", 1)[-1]
    return {
        "identifiers": {"pmid": pmid, "doi": (w.get("doi") or "").replace("https://doi.org/", ""), "openalex": (w.get("id") or "").rsplit("/", 1)[-1]},
        "title": w.get("title") or "",
        "abstract": resume_openalex(w.get("abstract_inverted_index")),
        "journal": {"iso_abbreviation": src.get("display_name") or "", "title": src.get("display_name") or ""},
        "publication_date": {"year": d[0], "month": d[1] if len(d) > 1 else "1", "day": d[2] if len(d) > 2 else "1"} if d[0] else {},
        "authors": auteurs,
        "source": "OpenAlex",
    }


def openalex(theme):
    depuis = (date.today() - timedelta(days=JOURS)).isoformat()
    q = urllib.parse.urlencode({"search": theme["openalex"], "filter": f"from_publication_date:{depuis},institutions.country_code:fr,type:article",
                                "sort": "publication_date:desc", "per-page": MAX_PAR_THEME, "mailto": CONTACT})
    res = json.loads(http("https://api.openalex.org/works?" + q)).get("results", [])
    time.sleep(0.3)
    return [lire_openalex(w) for w in res if w.get("title")]


# ------------------------------------------------------------------ Résumés en français
MODELES = ["gemini-flash-lite-latest", "gemini-2.5-flash-lite", "gemini-2.5-flash"]


def resumer(articles):
    cle = os.environ.get("GEMINI_API_KEY")
    a_faire = [a for a in articles if not a.get("fr") or not a.get("fr_long")]
    if not cle or not a_faire:
        print("  Résumés FR : " + ("rien à faire" if cle else "sauté (pas de secret GEMINI_API_KEY)"))
        return
    for i in range(0, len(a_faire), 8):
        lot = a_faire[i:i + 8]
        donnees = [{"id": cle_article(a), "titre": a["title"], "resume": (a.get("abstract") or "")[:700]} for a in lot]
        consigne = ("Tu aides un interne en pharmacie hospitalière à repérer des labos. Pour chaque article, écris en français : "
                    "« phrase » = UNE phrase simple (20 mots maximum) qui dit sur quoi porte la recherche ; "
                    "« resume » = 3 à 4 phrases simples (le contexte, ce qu'ils ont fait, ce qu'ils ont trouvé, pourquoi c'est intéressant). "
                    "N'invente rien au-delà du titre et du résumé fournis. Pas de « cette étude ». "
                    "Réponds uniquement par un objet JSON {id: {\"phrase\": ..., \"resume\": ...}}.\n\n" + json.dumps(donnees, ensure_ascii=False))
        for modele in MODELES:
            try:
                corps = json.dumps({"model": modele, "messages": [{"role": "user", "content": consigne}], "temperature": 0.2}).encode()
                rep = json.loads(http("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", corps,
                                      {"Content-Type": "application/json", "Authorization": "Bearer " + cle}, essais=2))
                contenu = rep["choices"][0]["message"]["content"]
                trouve = json.loads(re.search(r"\{.*\}", contenu, re.S).group(0))
                for a in lot:
                    r = trouve.get(cle_article(a))
                    if isinstance(r, str):
                        r = {"phrase": r}
                    if isinstance(r, dict):
                        if r.get("phrase"):
                            a["fr"] = str(r["phrase"]).strip()[:220]
                        if r.get("resume"):
                            a["fr_long"] = str(r["resume"]).strip()[:1200]
                break
            except Exception as e:
                print(f"    résumé FR : échec avec {modele} ({e})")
        time.sleep(4)
    print(f"  Résumés FR : {sum(1 for a in a_faire if a.get('fr_long'))} / {len(a_faire)}")


# ------------------------------------------------------------------ Fusion et écriture
def cle_article(a):
    i = a["identifiers"]
    return (i.get("doi") or "").lower() or ("pmid:" + i["pmid"] if i.get("pmid") else "oa:" + i.get("openalex", ""))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ancien = {}
    if SORTIE.exists():
        for a in json.loads(SORTIE.read_text(encoding="utf-8")).get("articles", []):
            ancien[cle_article(a)] = a
    aujourd_hui = date.today().isoformat()
    nouveaux, erreurs = {}, []
    for t in THEMES:
        for source, fonction in (("PubMed", pubmed), ("OpenAlex", openalex)):
            try:
                lot = fonction(t)
                print(f"  {t['nom']} · {source} : {len(lot)} article(s)")
            except Exception as e:
                erreurs.append(f"{source} {t['id']} : {e}")
                print(f"  {t['nom']} · {source} : ERREUR {e}")
                continue
            for a in lot:
                k = cle_article(a)
                deja = nouveaux.get(k) or ancien.get(k)
                if deja:
                    deja.setdefault("themes", [])
                    if t["id"] not in deja["themes"]:
                        deja["themes"].append(t["id"])
                    if a["source"] == "PubMed" and deja.get("source") == "OpenAlex":   # PubMed a les e-mails : on le préfère
                        a.update({"themes": deja["themes"], "fr": deja.get("fr"), "got": deja.get("got", aujourd_hui), "sources": ["PubMed", "OpenAlex"]})
                        nouveaux[k] = a
                    else:
                        deja.setdefault("sources", [deja.get("source")])
                        if a["source"] not in deja["sources"]:
                            deja["sources"].append(a["source"])
                        nouveaux[k] = deja
                else:
                    a.update({"themes": [t["id"]], "got": aujourd_hui, "sources": [a["source"]]})
                    nouveaux[k] = a
    tous = {**ancien, **nouveaux}
    limite = (date.today() - timedelta(days=GARDER_JOURS)).isoformat()
    garder = [a for a in tous.values() if a.get("got", aujourd_hui) >= limite]
    resumer(garder)
    garder.sort(key=lambda a: (a.get("got", ""), a.get("publication_date", {}).get("year", "")), reverse=True)
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    SORTIE.write_text(json.dumps({"generated": aujourd_hui, "erreurs": erreurs, "articles": garder}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"OK : {len(garder)} articles dans {SORTIE.name} ({len(nouveaux)} vus aujourd'hui, {len(erreurs)} erreur(s))")
    return 0 if len(erreurs) < 2 * len(THEMES) else 1


if __name__ == "__main__":
    sys.exit(main())
