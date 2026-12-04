"""
Plan de financement du projet : tableau EMPLOIS / RESSOURCES.

  Emplois (besoins)     : investissements, frais d'etablissement, besoin en fonds de
                          roulement de demarrage, autres besoins ;
  Ressources (moyens)   : apports en capital, comptes courants d'associes, subventions,
                          emprunts bancaires, credit-bail, autres ressources.

Le programme propose les lignes a partir des donnees financieres (investissements,
apports, prets, BFR de l'annee 1) ; le consultant les complete ou les corrige.
Tous les totaux, parts (%) et ratios sont CALCULES par le programme ; un plan
desequilibre (ressources differentes des emplois) est signale, jamais corrige d'office.
"""
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from . import commentaires as C
from .projection import Ligne, Projection, ProjectionInput

CATEGORIES_EMPLOIS = {
    "investissement": "Investissements",
    "frais_etablissement": "Frais d'établissement",
    "bfr": "Besoin en fonds de roulement de démarrage",
    "autre": "Autres besoins",
}
NATURES_RESSOURCES = {
    "apport": "Apport en capital / fonds propres",
    "compte_courant": "Comptes courants d'associés",
    "subvention": "Subventions",
    "emprunt": "Emprunt bancaire",
    "credit_bail": "Crédit-bail",
    "autre": "Autres ressources",
}
GROUPES = {  # regroupement des ressources pour les ratios
    "fonds_propres": ("apport", "compte_courant"),
    "subventions": ("subvention",),
    "endettement": ("emprunt", "credit_bail"),
    "autres": ("autre",),
}
LIBELLES_GROUPES = {"fonds_propres": "Fonds propres et quasi-fonds propres", "subventions": "Subventions",
                    "endettement": "Endettement (emprunts, crédit-bail)", "autres": "Autres ressources"}
TOLERANCE = 1  # FCFA


class PlanError(ValueError):
    pass


@dataclass
class LignePlan:
    libelle: str
    montant: float
    categorie: str = "autre"

    @staticmethod
    def from_dict(d: dict) -> "LignePlan":
        try:
            m = float(d.get("montant") or 0)
        except (TypeError, ValueError):
            m = 0.0
        return LignePlan(str(d.get("libelle") or "").strip(), m, str(d.get("categorie") or "autre"))


@dataclass
class PlanEmploisRessources:
    emplois: List[LignePlan] = field(default_factory=list)
    ressources: List[LignePlan] = field(default_factory=list)

    @staticmethod
    def from_dict(d: Optional[dict]) -> "PlanEmploisRessources":
        d = d or {}
        return PlanEmploisRessources([LignePlan.from_dict(x) for x in d.get("emplois") or [] if x],
                                     [LignePlan.from_dict(x) for x in d.get("ressources") or [] if x])

    @property
    def vide(self) -> bool:
        return not any(l.montant for l in self.emplois + self.ressources)

    def vers_dict(self) -> dict:
        return asdict(self)


# ----------------------------------------------------------------------
# Proposition a partir des donnees financieres
# ----------------------------------------------------------------------
_NATURE_APPORT = {"apport": "apport", "compte courant": "compte_courant", "compte_courant": "compte_courant",
                  "subvention": "subvention"}


def proposer(entree: Optional[ProjectionInput], proj: Optional[Projection] = None) -> PlanEmploisRessources:
    """Lignes proposees : investissements, BFR de demarrage (annee 1), apports et prets du plan de financement."""
    plan = PlanEmploisRessources()
    if entree is None:
        return plan
    for i in entree.investissements:
        if i.montant:
            plan.emplois.append(LignePlan(i.libelle or "Investissement", float(i.montant), "investissement"))
    if proj is not None and proj.augmentation_bfr and proj.augmentation_bfr[0] > 0:
        plan.emplois.append(LignePlan("Besoin en fonds de roulement de démarrage (année 1)",
                                      float(proj.augmentation_bfr[0]), "bfr"))
    for a in entree.apports:
        if a.montant:
            nature = _NATURE_APPORT.get((a.nature or "apport").lower(), "autre")
            plan.ressources.append(LignePlan(a.libelle or NATURES_RESSOURCES[nature], float(a.montant), nature))
    for p in entree.prets:
        if p.montant and p.inclure_plan_financement:
            nature = "credit_bail" if p.type == "CREDIT_BAIL" else "emprunt"
            plan.ressources.append(LignePlan(f"{p.libelle_type} — {p.libelle}" if p.libelle else p.libelle_type,
                                             float(p.montant), nature))
    return plan


# ----------------------------------------------------------------------
# Calcul
# ----------------------------------------------------------------------
def _r(x: float) -> int:
    return int(round(x))


def _ratio(a: float, b: float) -> Optional[float]:
    return a / b if b else None


@dataclass
class ResultatPlan:
    plan: PlanEmploisRessources
    total_emplois: int
    total_ressources: int
    ecart: int  # ressources - emplois
    emplois_par_categorie: Dict[str, int]
    ressources_par_nature: Dict[str, int]
    groupes: Dict[str, int]
    parts_groupes: Dict[str, Optional[float]]
    alertes: List[str]
    commentaires: List[str]

    @property
    def equilibre(self) -> bool:
        return abs(self.ecart) <= TOLERANCE

    def lignes(self) -> List[Ligne]:
        """Tableau [Rubrique, Montant, Part] pret a etre rendu (Word, HTML)."""
        te, tr = self.total_emplois, self.total_ressources
        out = [Ligne("EMPLOIS (besoins)", [None, None], "sous_total")]
        out += [Ligne(l.libelle or CATEGORIES_EMPLOIS.get(l.categorie, ""), [_r(l.montant), _ratio(l.montant, te)])
                for l in self.plan.emplois if l.montant]
        out.append(Ligne("TOTAL EMPLOIS", [te, 1.0 if te else None], "total"))
        out.append(Ligne("RESSOURCES (financement)", [None, None], "sous_total"))
        out += [Ligne(l.libelle or NATURES_RESSOURCES.get(l.categorie, ""), [_r(l.montant), _ratio(l.montant, tr)])
                for l in self.plan.ressources if l.montant]
        out.append(Ligne("TOTAL RESSOURCES", [tr, 1.0 if tr else None], "total"))
        if not self.equilibre:
            out.append(Ligne("Écart (ressources − emplois)", [self.ecart, None], "sous_total"))
        return out

    def lignes_structure(self) -> List[Ligne]:
        """Structure du financement par grande source."""
        tr = self.total_ressources
        out = [Ligne(LIBELLES_GROUPES[g], [v, _ratio(v, tr)]) for g, v in self.groupes.items() if v]
        out.append(Ligne("TOTAL", [tr, 1.0 if tr else None], "total"))
        return out

    def vers_json(self) -> Dict[str, Any]:
        def lignes(ls):
            return [{"libelle": l.libelle, "valeurs": l.valeurs, "style": l.style} for l in ls]

        return {"total_emplois": self.total_emplois, "total_ressources": self.total_ressources, "ecart": self.ecart,
                "equilibre": self.equilibre, "groupes": self.groupes, "parts_groupes": self.parts_groupes,
                "emplois_par_categorie": self.emplois_par_categorie,
                "ressources_par_nature": self.ressources_par_nature,
                "lignes": lignes(self.lignes()), "structure": lignes(self.lignes_structure()),
                "alertes": self.alertes, "commentaires": self.commentaires}


def calculer(plan: PlanEmploisRessources, nom: str = "Le promoteur") -> ResultatPlan:
    alertes: List[str] = []
    for cote, lignes, refs in (("Emplois", plan.emplois, CATEGORIES_EMPLOIS),
                               ("Ressources", plan.ressources, NATURES_RESSOURCES)):
        for k, l in enumerate(lignes, 1):
            if l.montant < 0:
                raise PlanError(f"{cote}, ligne {k} ({l.libelle or 'sans libellé'}) : montant négatif.")
            if l.categorie not in refs:
                l.categorie = "autre"
            if l.montant and not l.libelle:
                alertes.append(f"{cote}, ligne {k} : libellé manquant.")
    te = _r(sum(l.montant for l in plan.emplois))
    tr = _r(sum(l.montant for l in plan.ressources))
    ecart = tr - te
    par_cat = {c: _r(sum(l.montant for l in plan.emplois if l.categorie == c)) for c in CATEGORIES_EMPLOIS}
    par_nat = {c: _r(sum(l.montant for l in plan.ressources if l.categorie == c)) for c in NATURES_RESSOURCES}
    groupes = {g: sum(par_nat[c] for c in natures) for g, natures in GROUPES.items()}
    parts = {g: _ratio(v, tr) for g, v in groupes.items()}
    if not te:
        alertes.append("Aucun emploi (besoin) saisi.")
    if not tr:
        alertes.append("Aucune ressource (financement) saisie.")
    if te and tr and abs(ecart) > TOLERANCE:
        if ecart < 0:
            alertes.append(f"Plan déséquilibré : les ressources ne couvrent pas les emplois. Besoin non financé "
                           f"de {C.entier(-ecart)} FCFA.")
        else:
            alertes.append(f"Plan déséquilibré : les ressources dépassent les emplois de {C.entier(ecart)} FCFA "
                           "(à affecter, par exemple au fonds de roulement).")
    res = ResultatPlan(plan, te, tr, ecart, par_cat, par_nat, groupes, parts, alertes, [])
    res.commentaires = commenter(res, nom)
    return res


def commenter(r: ResultatPlan, nom: str) -> List[str]:
    """Commentaire du tableau, ecrit par le programme (aucun chiffre de l'IA)."""
    if not r.total_emplois:
        return []
    paras = []
    postes = [(CATEGORIES_EMPLOIS[c], v) for c, v in r.emplois_par_categorie.items() if v]
    detail = " ; ".join(f"{lib.lower()} : {C.montant(v)} ({C.pct(v / r.total_emplois)})" for lib, v in postes)
    paras.append(f"Le coût total du projet s'élève à {C.entier(r.total_emplois)} FCFA, réparti comme suit : {detail}.")
    if r.total_ressources:
        sources = [(LIBELLES_GROUPES[g].lower(), v) for g, v in r.groupes.items() if v]
        detail = ", ".join(f"{lib} à hauteur de {C.montant(v)} ({C.pct(v / r.total_ressources)})" for lib, v in sources)
        paras.append(f"Ce besoin est financé par {detail}.")
        fp = r.parts_groupes.get("fonds_propres")
        if fp is not None and r.groupes["endettement"]:
            paras.append(f"La contribution des promoteurs (fonds propres) représente {C.pct(fp)} du financement, "
                         f"contre {C.pct(r.parts_groupes['endettement'])} pour l'endettement sollicité.")
    if r.equilibre and r.total_ressources:
        paras.append("Le plan de financement est équilibré : les ressources mobilisées couvrent l'intégralité des "
                     "emplois.")
    return paras


# ----------------------------------------------------------------------
# Export Excel (formules conservees : le classeur reste modifiable)
# ----------------------------------------------------------------------
def classeur(r: ResultatPlan, titre: str, chemin: str) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    orange, orange_clair, gris = "F27F24", "FDF0E4", "F1F0F0"
    fin = Side(style="thin", color="D9D6D7")
    bord = Border(left=fin, right=fin, top=fin, bottom=fin)
    wb = Workbook()
    ws = wb.active
    ws.title = "Plan de financement"
    ws["A1"] = titre
    ws["A1"].font = Font(bold=True, size=14, color="B85A12")
    ws.append([])
    ws.append(["Rubrique", "Catégorie", "Montant (FCFA)", "Part"])
    for c in ws[3]:
        c.font, c.fill, c.border = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=orange), bord
    fmt_m, fmt_p = '#,##0;-#,##0;"–"', "0.0%"

    def bloc(entete, lignes, refs):
        ws.append([entete])
        ligne_entete = ws.max_row
        for c in ws[ligne_entete][:4]:
            c.font, c.fill, c.border = Font(bold=True), PatternFill("solid", fgColor=gris), bord
        debut = ws.max_row + 1
        for l in lignes:
            if l.montant:
                ws.append([l.libelle, refs.get(l.categorie, ""), _r(l.montant)])
        fin_ = ws.max_row
        ws.append([f"TOTAL {entete.split(' ')[0]}", "", f"=SUM(C{debut}:C{fin_})" if fin_ >= debut else 0])
        total = ws.max_row
        for k in range(debut, fin_ + 1):
            ws.cell(k, 4, f"=IF($C${total}=0,\"\",C{k}/$C${total})")
        ws.cell(total, 4, f"=IF(C{total}=0,\"\",1)")
        for c in ws[total][:4]:
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor=orange_clair)
        for k in range(debut, total + 1):
            for col in range(1, 5):
                ws.cell(k, col).border = bord
            ws.cell(k, 3).number_format, ws.cell(k, 4).number_format = fmt_m, fmt_p
        return total

    te = bloc("EMPLOIS (besoins)", r.plan.emplois, CATEGORIES_EMPLOIS)
    ws.append([])
    tr = bloc("RESSOURCES (financement)", r.plan.ressources, NATURES_RESSOURCES)
    ws.append([])
    ws.append(["Écart (ressources − emplois)", "", f"=C{tr}-C{te}"])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.cell(ws.max_row, 3).number_format = fmt_m
    ws.append([])
    ws.append(["Commentaire (calculé par le programme)"])
    ws.cell(ws.max_row, 1).font = Font(bold=True, color="B85A12")
    for p in r.commentaires + r.alertes:
        ws.append([p])
        ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=4)
        ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[ws.max_row].height = 15 * max(1, len(p) // 95 + 1)
    for col, w in zip("ABCD", (52, 34, 20, 10)):
        ws.column_dimensions[col].width = w
    os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
    wb.save(chemin)
    return chemin


def contenu_document(r: ResultatPlan, nom: str) -> Dict[str, Any]:
    """Contenu au format de befa.autres_documents.generer (Word + PDF)."""
    def tab(titre, lignes):
        return {"titre": titre, "entetes": ["Rubrique", "Montant (FCFA)", "Part"],
                "lignes": [[l.libelle, l.valeurs[0], _part(l.valeurs[1])] for l in lignes],
                "styles": [l.style for l in lignes]}

    sections = [{"titre": "Présentation", "paragraphes": r.commentaires or ["Plan de financement du projet."],
                 "puces": []}]
    if r.alertes:
        sections.append({"titre": "Points d'attention", "paragraphes": [], "puces": r.alertes})
    return {"titre": f"Plan de financement du projet — {nom}", "modele_id": "plan_financement",
            "avertissement": "Tableau calculé par le programme à partir des données du dossier : à relire avant "
                             "utilisation.",
            "sections": sections,
            "tableaux": [tab("Emplois et ressources du projet (FCFA)", r.lignes()),
                         tab("Structure du financement (FCFA)", r.lignes_structure())]}


def _part(v: Optional[float]) -> str:
    return "" if v is None else f"{v * 100:.1f} %".replace(".", ",")


def nom_fichier(nom: str) -> str:
    return re.sub(r"[^\w-]+", "_", f"Plan_de_financement_{nom}").strip("_")[:80]
