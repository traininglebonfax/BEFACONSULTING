"""
Roles et droits d'acces (Analyste, Directeur des operations, Direction generale),
tableau de bord, livrables, et plan de financement du projet (emplois / ressources).
"""
import io
import json
import os

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from befa import emplois_ressources as ER

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def environnement(tmp_path, monkeypatch):
    """Donnees isolees et authentification ACTIVE (contrairement aux autres fichiers de tests)."""
    monkeypatch.setenv("BEFA_DONNEES", str(tmp_path / "donnees"))
    monkeypatch.delenv("BEFA_AUTH_DESACTIVEE_TESTS", raising=False)
    for k in ("BEFA_MOT_DE_PASSE", "BEFA_UTILISATEUR", "BEFA_DG_MOT_DE_PASSE", "BEFA_DG_IDENTIFIANT"):
        monkeypatch.delenv(k, raising=False)
    from backend import auth

    auth._ECHECS.clear()


def client():
    from backend.app import app

    return TestClient(app)


def connecte(identifiant, mdp="motdepasse1"):
    c = client()
    r = c.post("/api/auth/connexion", json={"identifiant": identifiant, "mot_de_passe": mdp})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def equipe():
    """DG (premier compte), un DO cree par la DG, deux analystes crees par le DO."""
    c = client()
    assert c.get("/api/auth/etat").json() == {"premier_compte": True}
    r = c.post("/api/auth/initialiser", json={"identifiant": "dg", "nom": "Directrice Générale",
                                              "mot_de_passe": "motdepasse1"})
    assert r.status_code == 200
    dg = c
    assert dg.post("/api/befa/utilisateurs", json={"identifiant": "do", "nom": "Dir. Opérations",
                                                   "role": "directeur_operations",
                                                   "mot_de_passe": "motdepasse1"}).status_code == 200
    do = connecte("do")
    ids = {}
    for nom in ("ana1", "ana2"):
        r = do.post("/api/befa/utilisateurs", json={"identifiant": nom, "nom": nom.upper(), "role": "analyste",
                                                    "mot_de_passe": "motdepasse1"})
        assert r.status_code == 200
        ids[nom] = r.json()["id"]
    return {"dg": dg, "do": do, "ana1": connecte("ana1"), "ana2": connecte("ana2"), "ids": ids}


def exemple(nom="coreal"):
    with open(os.path.join(RACINE, "data", f"befa_exemple_{nom}.json"), encoding="utf-8") as f:
        return json.load(f)


# ----------------------------------------------------------------------
# Authentification
# ----------------------------------------------------------------------
def test_sans_session_tout_est_refuse():
    c = client()
    assert c.get("/api/befa/referentiels").status_code == 401
    assert c.get("/api/health").status_code == 200
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/connexion.html")
    assert c.get("/connexion.html").status_code == 200
    assert c.get("/assets/branding/logo_befa.png").status_code == 200


def test_premier_compte_une_seule_fois(equipe):
    r = client().post("/api/auth/initialiser", json={"identifiant": "pirate", "nom": "X", "mot_de_passe": "motdepasse1"})
    assert r.status_code == 403
    assert client().get("/api/auth/etat").json() == {"premier_compte": False}


def test_premier_compte_depuis_env(monkeypatch):
    monkeypatch.setenv("BEFA_MOT_DE_PASSE", "ancien-secret")
    monkeypatch.setenv("BEFA_UTILISATEUR", "befa")
    assert client().get("/api/auth/etat").json() == {"premier_compte": False}
    moi = connecte("befa", "ancien-secret").get("/api/auth/moi").json()
    assert moi["role"] == "direction_generale" and moi["direction"]


def test_connexion_mauvais_mot_de_passe_et_limitation(equipe):
    c = client()
    for _ in range(5):
        assert c.post("/api/auth/connexion", json={"identifiant": "ana1", "mot_de_passe": "faux"}).status_code == 401
    assert c.post("/api/auth/connexion", json={"identifiant": "ana1", "mot_de_passe": "motdepasse1"}).status_code == 429


def test_session_invalidee_si_compte_desactive(equipe):
    ana = equipe["ana1"]
    assert ana.get("/api/auth/moi").status_code == 200
    r = equipe["do"].put(f"/api/befa/utilisateurs/{equipe['ids']['ana1']}", json={"actif": False})
    assert r.status_code == 200
    assert ana.get("/api/auth/moi").status_code == 401
    assert client().post("/api/auth/connexion", json={"identifiant": "ana1", "mot_de_passe": "motdepasse1"}).status_code == 401


def test_changer_son_mot_de_passe(equipe):
    ana = equipe["ana1"]
    assert ana.post("/api/auth/mot-de-passe", json={"ancien": "faux", "nouveau": "nouveau-mdp"}).status_code == 422
    assert ana.post("/api/auth/mot-de-passe", json={"ancien": "motdepasse1", "nouveau": "nouveau-mdp"}).status_code == 200
    connecte("ana1", "nouveau-mdp")


# ----------------------------------------------------------------------
# Gestion des comptes : DG donne tous les acces, DO gere les analystes
# ----------------------------------------------------------------------
def test_qui_cree_quels_comptes(equipe):
    do, ana, dg = equipe["do"], equipe["ana1"], equipe["dg"]
    nouveau = {"identifiant": "x1", "nom": "X", "mot_de_passe": "motdepasse1"}
    assert do.post("/api/befa/utilisateurs", json={**nouveau, "role": "directeur_operations"}).status_code == 403
    assert do.post("/api/befa/utilisateurs", json={**nouveau, "role": "direction_generale"}).status_code == 403
    assert ana.post("/api/befa/utilisateurs", json={**nouveau, "role": "analyste"}).status_code == 403
    assert ana.get("/api/befa/utilisateurs").status_code == 403
    assert dg.post("/api/befa/utilisateurs", json={**nouveau, "role": "direction_generale"}).status_code == 200
    assert do.get("/api/auth/moi").json()["roles_attribuables"] == ["analyste"]
    assert len(dg.get("/api/auth/moi").json()["roles_attribuables"]) == 3


def test_do_ne_peut_pas_promouvoir_ni_modifier_la_direction(equipe):
    do, dg = equipe["do"], equipe["dg"]
    ana = equipe["ids"]["ana1"]
    assert do.put(f"/api/befa/utilisateurs/{ana}", json={"role": "directeur_operations"}).status_code == 403
    dg_id = dg.get("/api/auth/moi").json()["id"]
    assert do.put(f"/api/befa/utilisateurs/{dg_id}", json={"nom": "Autre"}).status_code == 403
    assert dg.put(f"/api/befa/utilisateurs/{ana}", json={"role": "directeur_operations"}).status_code == 200


def test_il_reste_toujours_une_direction_generale(equipe):
    dg = equipe["dg"]
    dg_id = dg.get("/api/auth/moi").json()["id"]
    assert dg.put(f"/api/befa/utilisateurs/{dg_id}", json={"actif": False}).status_code == 422
    from befa import utilisateurs as U

    with pytest.raises(U.UtilisateurError):
        U.modifier(U.obtenir(dg_id), dg_id, {"role": "analyste"})


def test_mots_de_passe_jamais_exposes(equipe):
    liste = equipe["dg"].get("/api/befa/utilisateurs").json()["utilisateurs"]
    assert len(liste) == 4 and all("hash" not in u and "sel" not in u for u in liste)
    brut = open(os.path.join(os.environ["BEFA_DONNEES"], "utilisateurs.json"), encoding="utf-8").read()
    assert "motdepasse1" not in brut


# ----------------------------------------------------------------------
# Dossiers : visibilite, export par dossier, livrables, honoraires
# ----------------------------------------------------------------------
def _dossier_de(c):
    ident = c.post("/api/befa/dossiers").json()["id"]
    d = exemple()
    assert c.put(f"/api/befa/dossiers/{ident}", json={"D": d, "RED": None}).status_code == 200
    return ident


def test_analyste_ne_voit_que_ses_dossiers(equipe):
    a1, a2, do = equipe["ana1"], equipe["ana2"], equipe["do"]
    ident = _dossier_de(a1)
    assert [x["id"] for x in a1.get("/api/befa/dossiers").json()] == [ident]
    assert a2.get("/api/befa/dossiers").json() == []
    assert a2.get(f"/api/befa/dossiers/{ident}").status_code == 404
    assert a2.put(f"/api/befa/dossiers/{ident}", json={"D": {}}).status_code == 404
    assert [x["id"] for x in do.get("/api/befa/dossiers").json()] == [ident]
    # assignation par le DO
    r = do.put(f"/api/befa/dossiers/{ident}/acces", json={"analystes": [equipe["ids"]["ana2"]], "export": []})
    assert r.status_code == 200
    assert a2.get(f"/api/befa/dossiers/{ident}").status_code == 200
    assert a1.delete(f"/api/befa/dossiers/{ident}").status_code == 403


def test_analyste_ne_genere_rien_sans_autorisation(equipe):
    a1, do = equipe["ana1"], equipe["do"]
    ident = _dossier_de(a1)
    d = exemple()
    assert a1.get(f"/api/befa/dossiers/{ident}/droits").json()["exporter"] is False
    corps = {"dossier": d, "banques": ["sib"], "dossier_id": ident}
    assert a1.post("/api/befa/courriers/preparer", json=corps).status_code == 403
    assert a1.post("/api/befa/courriers/preparer", json={**corps, "dossier_id": ""}).status_code == 403
    assert a1.post("/api/befa/documents/preparer", json={"dossier": d, "modele_id": "x", "dossier_id": ident}).status_code == 403
    assert a1.post("/api/befa/generer", data={"dossier": json.dumps(d), "dossier_id": ident}).status_code == 403
    d["plan_financement_projet"] = {"emplois": [{"libelle": "Machine", "montant": 100, "categorie": "investissement"}],
                                    "ressources": [{"libelle": "Apport", "montant": 100, "categorie": "apport"}]}
    assert a1.post("/api/befa/plan-financement/generer", json={"dossier": d, "dossier_id": ident}).status_code == 403
    assert a1.get("/api/befa/admin/banques").status_code == 403
    assert a1.get("/api/befa/tableau-de-bord").status_code == 403
    # le DO autorise l'export pour CE dossier
    assert do.put(f"/api/befa/dossiers/{ident}/acces", json={"analystes": [], "export": [equipe["ids"]["ana1"]]}).status_code == 200
    assert a1.get(f"/api/befa/dossiers/{ident}/droits").json()["exporter"] is True
    r = a1.post("/api/befa/plan-financement/generer", json={"dossier": d, "dossier_id": ident})
    assert r.status_code == 200, r.text
    assert a1.get(r.json()["xlsx"]).status_code == 200
    assert equipe["ana2"].get(r.json()["xlsx"]).status_code == 404  # fichier d'un autre utilisateur
    # ... mais pas pour un autre dossier
    autre = _dossier_de(a1)
    assert a1.post("/api/befa/plan-financement/generer", json={"dossier": d, "dossier_id": autre}).status_code == 403


def test_livrables_reserves_a_la_direction(equipe):
    a1, do = equipe["ana1"], equipe["do"]
    ident = _dossier_de(a1)
    fichier = [("fichiers", ("BP_signe.pdf", b"%PDF-1.4 livrable", "application/pdf"))]
    assert a1.post(f"/api/befa/dossiers/{ident}/livrables", files=fichier).status_code == 403
    r = do.post(f"/api/befa/dossiers/{ident}/livrables", files=fichier, data={"titre": "BP final signé"})
    assert r.status_code == 200
    versions = a1.get(f"/api/befa/dossiers/{ident}/versions").json()["versions"]
    assert versions[0]["type"] == "livrable" and versions[0]["par"] == "Dir. Opérations"
    lien = f"/api/befa/dossiers/{ident}/versions/{versions[0]['version']}/BP_signe.pdf"
    assert a1.get(lien).status_code == 403  # telecharger = exporter
    assert do.get(lien).status_code == 200


def test_honoraires_et_tableau_de_bord(equipe):
    a1, do, dg = equipe["ana1"], equipe["do"], equipe["dg"]
    i1, i2 = _dossier_de(a1), _dossier_de(do)
    assert a1.put(f"/api/befa/dossiers/{i1}/finances", json={"honoraires": 1000}).status_code == 403
    assert do.put(f"/api/befa/dossiers/{i1}/finances", json={"honoraires": "2 500 000", "encaisse": 1_000_000}).status_code == 200
    assert do.put(f"/api/befa/dossiers/{i2}/finances", json={"honoraires": 500_000, "encaisse": 600_000}).status_code == 422
    assert do.put(f"/api/befa/dossiers/{i2}/finances", json={"honoraires": 500_000}).status_code == 200
    d = exemple()
    d["plan_financement_projet"] = {"emplois": [{"libelle": "Machine", "montant": 100}],
                                    "ressources": [{"libelle": "Apport", "montant": 100, "categorie": "apport"}]}
    assert do.post("/api/befa/plan-financement/generer", json={"dossier": d, "dossier_id": i1}).status_code == 200
    tb = dg.get("/api/befa/tableau-de-bord").json()
    ind = tb["indicateurs"]
    assert ind["dossiers"] == 2 and ind["dossiers_generes"] == 1 and ind["documents_generes"] == 1
    assert ind["chiffre_affaires"] == 3_000_000 and ind["encaisse"] == 1_000_000 and ind["reste_a_encaisser"] == 2_000_000
    assert tb["par_type"] == [["Plan de financement", 1]]
    ligne = next(x for x in tb["dossiers"] if x["id"] == i1)
    assert ligne["proprietaire"] == "ANA1" and ligne["reste"] == 1_500_000
    assert do.get("/api/befa/tableau-de-bord?annee=1999").json()["indicateurs"]["dossiers"] == 0


def test_ancien_outil_excel_reserve_a_la_direction(equipe):
    assert equipe["ana1"].get("/api/download/inconnu").status_code == 403
    assert equipe["do"].get("/api/download/inconnu").status_code == 404


# ----------------------------------------------------------------------
# Plan de financement du projet (emplois / ressources)
# ----------------------------------------------------------------------
def _plan(emplois, ressources):
    return ER.PlanEmploisRessources.from_dict({
        "emplois": [{"libelle": l, "montant": m, "categorie": c} for l, m, c in emplois],
        "ressources": [{"libelle": l, "montant": m, "categorie": c} for l, m, c in ressources]})


def test_plan_equilibre_parts_et_commentaire():
    r = ER.calculer(_plan([("Foreuse", 80_000_000, "investissement"), ("BFR", 20_000_000, "bfr")],
                          [("Apport promoteur", 30_000_000, "apport"), ("CMT banque", 70_000_000, "emprunt")]), "ETTS")
    assert r.equilibre and r.total_emplois == r.total_ressources == 100_000_000
    assert r.parts_groupes["fonds_propres"] == pytest.approx(0.30) and r.parts_groupes["endettement"] == pytest.approx(0.70)
    assert r.alertes == []
    assert r.commentaires[0].replace(" ", " ").replace(" ", " ").startswith(
        "Le coût total du projet s'élève à 100 000 000 FCFA, réparti comme suit : investissements : 80 millions FCFA (80 %)")
    assert "30 %" in r.commentaires[2] and "70 %" in r.commentaires[2]
    libelles = [l.libelle for l in r.lignes()]
    assert libelles[0] == "EMPLOIS (besoins)" and "TOTAL RESSOURCES" in libelles and "Écart (ressources − emplois)" not in libelles


def test_plan_desequilibre_signale():
    r = ER.calculer(_plan([("Machine", 100, "investissement")], [("Apport", 60, "apport")]))
    assert not r.equilibre and r.ecart == -40
    assert any("Besoin non financé de 40 FCFA" in a for a in r.alertes)
    assert r.lignes()[-1].libelle == "Écart (ressources − emplois)"
    with pytest.raises(ER.PlanError):
        ER.calculer(_plan([("Machine", -1, "investissement")], []))


def test_plan_propose_depuis_les_donnees_financieres():
    from befa.projection import ProjectionInput, calculer_projection

    p = exemple()["projection"]
    entree = ProjectionInput.from_dict(p)
    plan = ER.proposer(entree, calculer_projection(ProjectionInput.from_dict(p)))
    assert sum(l.montant for l in plan.emplois if l.categorie == "investissement") == 2_700_702_260
    assert {l.categorie for l in plan.ressources} <= set(ER.NATURES_RESSOURCES)
    assert all("spot" not in l.libelle.lower() for l in plan.ressources)  # credit de campagne exclu
    r = client_direction().post("/api/befa/plan-financement/proposer", json={"projection": p})
    assert r.status_code == 200 and len(r.json()["emplois"]) == len(plan.emplois)


def client_direction():
    c = client()
    c.post("/api/auth/initialiser", json={"identifiant": "dg", "nom": "DG", "mot_de_passe": "motdepasse1"})
    return c


def test_plan_excel_avec_formules(tmp_path):
    r = ER.calculer(_plan([("Foreuse", 80, "investissement"), ("Frais", 20, "frais_etablissement")],
                          [("Apport", 25, "apport"), ("Prêt", 75, "emprunt")]), "ETTS")
    chemin = ER.classeur(r, "Plan de financement — ETTS", str(tmp_path / "plan.xlsx"))
    ws = load_workbook(chemin).active
    valeurs = [[c.value for c in ligne] for ligne in ws.iter_rows()]
    totaux = [v for v in valeurs if v[0] and str(v[0]).startswith("TOTAL")]
    assert totaux[0][2] == "=SUM(C5:C6)" and totaux[1][2].startswith("=SUM(")
    assert any(v[0] == "Écart (ressources − emplois)" for v in valeurs)


def test_plan_dans_le_document_word():
    from befa.document import construire
    from befa.dossier import DossierBEFA
    from befa.projection import calculer_projection

    d = exemple()
    d["plan_financement_projet"] = {
        "emplois": [{"libelle": "Usine", "montant": 900, "categorie": "investissement"}],
        "ressources": [{"libelle": "Apport", "montant": 300, "categorie": "apport"},
                       {"libelle": "CMT", "montant": 600, "categorie": "emprunt"}]}
    dossier = DossierBEFA.from_dict(d)
    R = construire(dossier, None, calculer_projection(dossier.projection), None)
    texte = "\n".join(p.text for p in R.doc.paragraphs)
    assert "Plan de financement du projet" in texte
    cellules = {c.text for t in R.doc.tables for row in t.rows for c in row.cells}
    assert {"EMPLOIS (besoins)", "TOTAL RESSOURCES", "Structure du financement"} <= cellules


def test_document_plan_word_sans_pdf(tmp_path):
    from befa import autres_documents
    from befa.dossier import DossierBEFA

    dossier = DossierBEFA.from_dict(exemple())
    r = ER.calculer(_plan([("Usine", 900, "investissement")], [("Apport", 900, "apport")]), dossier.nom)
    res = autres_documents.generer(dossier, ER.contenu_document(r, dossier.nom), str(tmp_path), pdf=False)
    from docx import Document

    doc = Document(res["docx"])
    cellules = {c.text for t in doc.tables for row in t.rows for c in row.cells}
    assert "TOTAL EMPLOIS" in cellules and "100,0 %" in cellules


# ----------------------------------------------------------------------
# Document modele joint a un type « Autres documents » (l'IA s'en inspire)
# ----------------------------------------------------------------------
def _docx(texte):
    from docx import Document

    doc, flux = Document(), io.BytesIO()
    for t in texte.split("\n"):
        doc.add_paragraph(t)
    doc.save(flux)
    return flux.getvalue()


def test_joindre_un_modele_au_type(equipe):
    do, ana = equipe["do"], equipe["ana1"]
    modeles = do.get("/api/befa/admin/modeles").json()
    m = modeles[0]
    fichier = {"fichier": ("Contrat type BEFA.docx", _docx("Article 1 — Objet\nArticle 2 — Durée"), "application/octet-stream")}
    assert ana.post(f"/api/befa/admin/modeles/{m['id']}/exemple", files=fichier).status_code == 403
    r = do.post(f"/api/befa/admin/modeles/{m['id']}/exemple", files=fichier)
    assert r.status_code == 200 and r.json()["exemple"]["fichier"] == "Contrat_type_BEFA.docx"
    assert r.json()["exemple"]["par"] == "Dir. Opérations"
    # modifier le type (formulaire d'administration) ne retire pas le modele joint
    assert do.post("/api/befa/admin/modeles", json={**m, "consigne": "Nouvelle consigne", "exemple": None}).status_code == 200
    ref = next(x for x in ana.get("/api/befa/referentiels").json()["modeles"] if x["id"] == m["id"])
    assert ref["exemple"]["fichier"] == "Contrat_type_BEFA.docx" and ref["consigne"] == "Nouvelle consigne"
    assert do.get(f"/api/befa/admin/modeles/{m['id']}/exemple").content.startswith(b"PK")
    assert ana.get(f"/api/befa/admin/modeles/{m['id']}/exemple").status_code == 403
    # formats refuses / fichier vide
    assert do.post(f"/api/befa/admin/modeles/{m['id']}/exemple", files={"fichier": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 422
    assert do.post(f"/api/befa/admin/modeles/{m['id']}/exemple", files={"fichier": ("vide.txt", b"", "text/plain")}).status_code == 422
    # retrait
    assert do.delete(f"/api/befa/admin/modeles/{m['id']}/exemple").json()["exemple"] is None
    assert do.get(f"/api/befa/admin/modeles/{m['id']}/exemple").status_code == 404


def test_l_ia_recoit_le_modele(equipe, monkeypatch):
    from befa import autres_documents, referentiels
    from befa.dossier import DossierBEFA

    m = referentiels.lister("modeles")[0]
    referentiels.joindre_exemple(m["id"], "modele.txt", "ARTICLE 1 - OBJET\nClause type de confidentialite.".encode(), "DG")
    recu = {}

    def faux_appeler(contenu, **kw):
        recu["contenu"] = contenu
        return {"titre": "Contrat", "sections": [{"titre": "Article 1", "paragraphes": ["Texte"], "puces": []}],
                "informations_manquantes": []}

    monkeypatch.setattr(autres_documents, "appeler", faux_appeler)
    res = autres_documents.preparer(DossierBEFA.from_dict(exemple()), None, referentiels.obtenir("modeles", m["id"]))
    textes = "\n".join(b.get("text", "") for b in recu["contenu"])
    assert "Clause type de confidentialite" in textes and "DOCUMENT MODÈLE" in textes
    assert "n'en reprends aucune donnée propre" in textes
    assert res["inspire_de"] == "modele.txt"
    # sans modele : aucun bloc supplementaire
    referentiels.retirer_exemple(m["id"])
    res = autres_documents.preparer(DossierBEFA.from_dict(exemple()), None, referentiels.obtenir("modeles", m["id"]))
    assert res["inspire_de"] == "" and len(recu["contenu"]) == 2


def test_supprimer_le_type_supprime_son_modele(equipe):
    from befa import referentiels

    m = referentiels.lister("modeles")[0]
    referentiels.joindre_exemple(m["id"], "modele.txt", b"Exemple", "DG")
    dossier = referentiels._dossier_exemple(m["id"])
    assert os.path.isdir(dossier)
    referentiels.supprimer("modeles", m["id"])
    assert not os.path.exists(dossier)
