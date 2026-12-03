import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collecter as c

XML = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article><Journal><Title>Blood</Title><ISOAbbreviation>Blood</ISOAbbreviation><JournalIssue><PubDate><Year>2027</Year><Month>Jan</Month></PubDate></JournalIssue></Journal>
<ArticleTitle>GPVI in <i>arterial</i> thrombosis.</ArticleTitle><Abstract><AbstractText>Background.</AbstractText><AbstractText>Results.</AbstractText></Abstract>
<AuthorList><Author><LastName>Dupont</LastName><ForeName>A</ForeName><AffiliationInfo><Affiliation>Inserm U1176, Le Kremlin-Bicetre, France.</Affiliation></AffiliationInfo></Author>
<Author><LastName>Martin</LastName><ForeName>Claire</ForeName><AffiliationInfo><Affiliation>Inserm U1176, Paris, France. Electronic address: c@x.fr.</Affiliation></AffiliationInfo></Author></AuthorList>
<ArticleDate><Year>2026</Year><Month>11</Month><Day>20</Day></ArticleDate></Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1/ABC</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>"""

def test_pubmed():
    a = c.lire_pubmed_xml(XML)[0]
    assert a["identifiers"] == {"pmid": "123", "doi": "10.1/ABC"}
    assert a["title"] == "GPVI in arterial thrombosis."
    assert a["abstract"] == "Background. Results."
    assert a["publication_date"] == {"year": "2026", "month": "11", "day": "20"}
    assert a["authors"][-1]["affiliations"][0].endswith("c@x.fr.")

def test_openalex():
    w = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/abc", "title": "T", "publication_date": "2026-11-21",
         "abstract_inverted_index": {"Hello": [0], "world": [1]}, "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/123"},
         "primary_location": {"source": {"display_name": "Blood"}},
         "authorships": [{"author": {"display_name": "Claire Martin"}, "raw_affiliation_strings": ["Inserm, Lyon, France"]}]}
    a = c.lire_openalex(w)
    assert a["abstract"] == "Hello world" and a["identifiers"]["pmid"] == "123"
    assert a["authors"][0]["last_name"] == "Martin" and c.cle_article(a) == "10.1/abc"
    assert c.cle_article(c.lire_pubmed_xml(XML)[0]) == "10.1/abc"   # même article => fusionné

def test_fusion(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "SORTIE", tmp_path / "p.json")
    pm = c.lire_pubmed_xml(XML)[0]
    oa = c.lire_openalex({"id": "W1", "doi": "https://doi.org/10.1/abc", "title": "T", "publication_date": "2026-11-21", "authorships": []})
    monkeypatch.setattr(c, "pubmed", lambda t: [json.loads(json.dumps(pm))] if t["id"] == "hemo" else [])
    monkeypatch.setattr(c, "openalex", lambda t: [json.loads(json.dumps(oa))] if t["id"] in ("hemo", "athero") else [])
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert c.main() == 0
    arts = json.loads((tmp_path / "p.json").read_text())["articles"]
    assert len(arts) == 1 and arts[0]["source"] == "PubMed"
    assert sorted(arts[0]["themes"]) == ["athero", "hemo"] and sorted(arts[0]["sources"]) == ["OpenAlex", "PubMed"]

def test_resumes(monkeypatch):
    a = c.lire_pubmed_xml(XML)[0]
    rep = {"choices": [{"message": {"content": "```json\n" + json.dumps({"10.1/abc": {"phrase": "Bloquer GPVI.", "resume": "Contexte. Méthode. Résultat."}}) + "\n```"}}]}
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(c, "http", lambda *a, **k: json.dumps(rep).encode())
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    c.resumer([a])
    assert a["fr"] == "Bloquer GPVI." and a["fr_long"].startswith("Contexte")
