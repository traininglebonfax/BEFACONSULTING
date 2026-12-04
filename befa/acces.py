"""
Droits d'acces par dossier, honoraires et tableau de bord.

  donnees/dossiers/<id>/acces.json
    proprietaire  : id de l'utilisateur qui a cree le dossier
    analystes     : analystes auxquels le dossier est assigne (ils le voient et le modifient)
    export        : analystes autorises a GENERER et EXPORTER les documents de CE dossier
                    (autorisation donnee par le Directeur des operations ou la Direction generale)
    honoraires    : honoraires factures au client (FCFA), saisis par la direction
    encaisse      : montant deja encaisse (FCFA)

Regles :
  - Direction (DO, DG) : voit, modifie, genere et exporte tous les dossiers ;
  - Analyste : voit et modifie les dossiers qu'il a crees ou qui lui sont assignes ;
    genere / exporte uniquement s'il figure dans `export` pour ce dossier.
Un dossier anterieur a la gestion des acces (sans acces.json) n'est visible que de la direction,
qui peut l'assigner.
"""
import json
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import stockage, utilisateurs as U

TYPES_LIBELLES = {"business_plan": "Business Plan", "courriers": "Demandes de financement",
                  "plan_financement": "Plan de financement", "livrable": "Livrables importés"}


def _chemin(ident: str, creer: bool = False) -> str:
    return os.path.join(stockage._racine(ident, creer=creer), "acces.json")


def vide() -> Dict[str, Any]:
    return {"proprietaire": None, "analystes": [], "export": [], "honoraires": None, "encaisse": None,
            "cree_le": "", "finances_maj_par": "", "finances_maj_le": ""}


def lire(ident: str) -> Dict[str, Any]:
    try:
        with open(_chemin(ident), encoding="utf-8") as f:
            return {**vide(), **json.load(f)}
    except (FileNotFoundError, stockage.StockageError, ValueError):
        return vide()


def _ecrire(ident: str, data: Dict[str, Any]):
    chemin = _chemin(ident, creer=True)
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, chemin)


def _maintenant() -> str:
    return datetime.now().isoformat(timespec="seconds")


def initialiser(ident: str, createur: Dict[str, Any]):
    """A la creation d'un dossier : le createur en est le proprietaire."""
    a = lire(ident)
    if a["proprietaire"] is None:
        a["proprietaire"] = createur["id"]
        a["cree_le"] = a["cree_le"] or _maintenant()
        _ecrire(ident, a)


def existe(ident: str) -> bool:
    try:
        return os.path.exists(_chemin(ident))
    except stockage.StockageError:
        return False


# ----------------------------------------------------------------------
# Controles
# ----------------------------------------------------------------------
def peut_voir(u: Dict[str, Any], ident: str) -> bool:
    if U.est_direction(u):
        return True
    a = lire(ident)
    return a["proprietaire"] == u["id"] or u["id"] in a["analystes"]


def peut_exporter(u: Dict[str, Any], ident: Optional[str]) -> bool:
    """Generer et telecharger les documents du dossier."""
    if U.est_direction(u):
        return True
    if not ident:
        return False
    return peut_voir(u, ident) and u["id"] in lire(ident)["export"]


def droits(u: Dict[str, Any], ident: Optional[str]) -> Dict[str, bool]:
    voir = True if not ident else peut_voir(u, ident)
    return {"voir": voir, "exporter": voir and peut_exporter(u, ident), "direction": U.est_direction(u),
            "livrables": U.est_direction(u), "supprimer": U.est_direction(u)}


# ----------------------------------------------------------------------
# Modifications (direction uniquement : controle fait par la route)
# ----------------------------------------------------------------------
def definir_acces(ident: str, analystes: List[str], export: List[str]) -> Dict[str, Any]:
    comptes = {x["id"]: x for x in U.lister()}
    inconnus = [i for i in list(analystes) + list(export) if i not in comptes or comptes[i]["role"] != U.ANALYSTE]
    if inconnus:
        raise U.UtilisateurError("Seuls des comptes Analyste peuvent être assignés à un dossier.")
    stockage._racine(ident)  # dossier existant
    a = lire(ident)
    a["analystes"] = sorted(set(analystes) | set(export))  # autoriser l'export suppose l'acces au dossier
    a["export"] = sorted(set(export))
    _ecrire(ident, a)
    return a


def definir_finances(ident: str, honoraires: Any, encaisse: Any, auteur: Dict[str, Any]) -> Dict[str, Any]:
    def montant(v, nom):
        if v in (None, ""):
            return None
        try:
            x = float(str(v).replace(" ", "").replace(" ", "").replace(",", "."))
        except ValueError:
            raise U.UtilisateurError(f"{nom} : montant invalide.")
        if x < 0:
            raise U.UtilisateurError(f"{nom} : le montant ne peut pas être négatif.")
        return round(x)

    stockage._racine(ident)
    h, e = montant(honoraires, "Honoraires"), montant(encaisse, "Montant encaissé")
    if h is not None and e is not None and e > h:
        raise U.UtilisateurError("Le montant encaissé dépasse les honoraires facturés.")
    a = lire(ident)
    a.update(honoraires=h, encaisse=e, finances_maj_par=auteur["id"], finances_maj_le=_maintenant())
    _ecrire(ident, a)
    return a


# ----------------------------------------------------------------------
# Tableau de bord
# ----------------------------------------------------------------------
def _libelle_type(t: str, modeles: Dict[str, str]) -> str:
    return TYPES_LIBELLES.get(t) or modeles.get(t) or t.replace("_", " ").capitalize()


def tableau_de_bord(annee: Optional[str] = None) -> Dict[str, Any]:
    """Nombre de dossiers (business), documents generes, chiffre d'affaires (honoraires) et encaissements.

    `annee` (ex. "2026") : ne retient que les dossiers crees cette annee-la."""
    from . import referentiels

    try:
        modeles = {m["id"]: m["titre"] for m in referentiels.lister("modeles")}
    except referentiels.ReferentielError:
        modeles = {}
    noms = U.noms()
    lignes, par_type, par_profil, par_analyste = [], {}, {}, {}
    annees = set()
    for d in stockage.lister_dossiers():
        a = lire(d["id"])
        cree = a["cree_le"] or d["enregistre_le"]
        if cree[:4]:
            annees.add(cree[:4])
        if annee and cree[:4] != annee:
            continue
        try:
            versions = stockage.lister_versions(d["id"])
        except stockage.StockageError:
            versions = []
        generes = [v for v in versions if v.get("type") != "livrable"]
        livrables = [v for v in versions if v.get("type") == "livrable"]
        for v in generes:
            lib = _libelle_type(v.get("type", "document"), modeles)
            par_type[lib] = par_type.get(lib, 0) + 1
        profil = d["variante"] or "non précisé"
        par_profil[profil] = par_profil.get(profil, 0) + 1
        equipe = sorted(set(([a["proprietaire"]] if a["proprietaire"] else []) + a["analystes"]))
        for uid in equipe:
            par_analyste[noms.get(uid, "?")] = par_analyste.get(noms.get(uid, "?"), 0) + 1
        lignes.append({
            "id": d["id"], "nom": d["nom"], "projet": d["projet"], "variante": d["variante"],
            "cree_le": cree, "enregistre_le": d["enregistre_le"],
            "proprietaire": noms.get(a["proprietaire"], "") if a["proprietaire"] else "",
            "analystes": [{"id": i, "nom": noms.get(i, "?"), "export": i in a["export"]} for i in a["analystes"]],
            "documents_generes": len(generes), "livrables": len(livrables),
            "derniere_generation": generes[0].get("cree_le", "") if generes else "",
            "honoraires": a["honoraires"], "encaisse": a["encaisse"],
            "reste": (a["honoraires"] or 0) - (a["encaisse"] or 0) if a["honoraires"] is not None else None,
        })
    ca = sum(x["honoraires"] or 0 for x in lignes)
    enc = sum(x["encaisse"] or 0 for x in lignes)
    return {
        "annee": annee or "", "annees": sorted(annees, reverse=True),
        "indicateurs": {
            "dossiers": len(lignes),
            "dossiers_generes": sum(1 for x in lignes if x["documents_generes"]),
            "documents_generes": sum(x["documents_generes"] for x in lignes),
            "livrables": sum(x["livrables"] for x in lignes),
            "chiffre_affaires": ca, "encaisse": enc, "reste_a_encaisser": ca - enc,
            "dossiers_sans_honoraires": sum(1 for x in lignes if x["honoraires"] is None),
        },
        "par_type": sorted(par_type.items(), key=lambda x: -x[1]),
        "par_profil": par_profil,
        "par_analyste": sorted(par_analyste.items(), key=lambda x: -x[1]),
        "dossiers": lignes,
    }
