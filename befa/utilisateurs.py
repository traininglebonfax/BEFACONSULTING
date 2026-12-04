"""
Comptes utilisateurs, roles et sessions.

Trois roles :
  - analyste               : constitue les dossiers (saisie, imports). N'exporte et ne genere
                             aucun document, sauf autorisation donnee pour un dossier precis
                             par le Directeur des operations ou la Direction generale ;
  - directeur_operations   : genere et exporte les documents, importe les livrables, voit le
                             tableau de bord, saisit les honoraires des dossiers, cree et gere
                             les comptes ANALYSTE ;
  - direction_generale     : memes droits, et seule a pouvoir creer ou modifier les comptes
                             Directeur des operations et Direction generale.

Stockage : <donnees>/utilisateurs.json (mots de passe haches PBKDF2-SHA256, sel aleatoire).
Session : jeton signe (HMAC-SHA256, cle aleatoire conservee dans <donnees>/.cle_session),
invalide des que le compte est desactive ou que son mot de passe change (compteur `version`).

Premier demarrage : si aucun compte n'existe, le compte Direction generale est cree
  - depuis BEFA_DG_IDENTIFIANT / BEFA_DG_MOT_DE_PASSE (ou, a defaut, l'ancien couple
    BEFA_UTILISATEUR / BEFA_MOT_DE_PASSE) s'ils sont definis dans .env ;
  - sinon depuis la page de connexion (formulaire « premier compte »), une seule fois.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from .referentiels import dossier_donnees

ANALYSTE, DO, DG = "analyste", "directeur_operations", "direction_generale"
ROLES = {ANALYSTE: "Analyste", DO: "Directeur des opérations", DG: "Direction générale"}
DIRECTION = (DO, DG)
DUREE_SESSION = 12 * 3600  # secondes
ITERATIONS = 240_000
LONGUEUR_MIN_MDP = 8
_IDENTIFIANT = re.compile(r"^[a-z0-9._@-]{2,60}$")
_VERROU = threading.Lock()


class UtilisateurError(ValueError):
    """Saisie invalide (message lisible)."""


class PermissionRefusee(UtilisateurError):
    """L'utilisateur n'a pas le droit d'effectuer cette action."""


# ----------------------------------------------------------------------
# Stockage
# ----------------------------------------------------------------------
def _fichier() -> str:
    return os.path.join(dossier_donnees(), "utilisateurs.json")


def _lire() -> List[Dict[str, Any]]:
    try:
        with open(_fichier(), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def _ecrire(liste: List[Dict[str, Any]]):
    chemin = _fichier()
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(liste, f, ensure_ascii=False, indent=1)
    os.replace(tmp, chemin)


def _maintenant() -> str:
    return datetime.now().isoformat(timespec="seconds")


def public(u: Dict[str, Any]) -> Dict[str, Any]:
    """Representation sans secret (envoyee au navigateur)."""
    return {"id": u["id"], "identifiant": u["identifiant"], "nom": u["nom"], "role": u["role"],
            "libelle_role": ROLES.get(u["role"], u["role"]), "actif": u.get("actif", True),
            "cree_le": u.get("cree_le", ""), "cree_par": u.get("cree_par", ""),
            "derniere_connexion": u.get("derniere_connexion", "")}


def est_direction(u: Optional[Dict[str, Any]]) -> bool:
    return bool(u) and u.get("role") in DIRECTION


# ----------------------------------------------------------------------
# Mots de passe
# ----------------------------------------------------------------------
def _hacher(mot_de_passe: str, sel: Optional[str] = None) -> Dict[str, str]:
    sel = sel or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"), bytes.fromhex(sel), ITERATIONS)
    return {"sel": sel, "hash": h.hex()}


def _controler_mdp(mot_de_passe: str):
    if not isinstance(mot_de_passe, str) or len(mot_de_passe) < LONGUEUR_MIN_MDP:
        raise UtilisateurError(f"Le mot de passe doit comporter au moins {LONGUEUR_MIN_MDP} caractères.")


def _normaliser_identifiant(identifiant: str) -> str:
    i = (identifiant or "").strip().lower()
    if not _IDENTIFIANT.match(i):
        raise UtilisateurError("Identifiant invalide : 2 à 60 caractères (lettres, chiffres, point, tiret, @).")
    return i


# ----------------------------------------------------------------------
# Lecture
# ----------------------------------------------------------------------
def aucun_compte() -> bool:
    return not _lire()


def lister() -> List[Dict[str, Any]]:
    return [public(u) for u in sorted(_lire(), key=lambda x: (x["role"] != DG, x["role"] != DO, x["nom"].lower()))]


def obtenir(ident: str) -> Optional[Dict[str, Any]]:
    return next((u for u in _lire() if u["id"] == ident), None)


def noms() -> Dict[str, str]:
    """{id: nom} de tous les comptes (affichage)."""
    return {u["id"]: u["nom"] for u in _lire()}


def authentifier(identifiant: str, mot_de_passe: str) -> Optional[Dict[str, Any]]:
    i = (identifiant or "").strip().lower()
    u = next((x for x in _lire() if x["identifiant"] == i), None)
    # Hachage effectue meme si le compte n'existe pas : duree de reponse identique.
    calcule = _hacher(mot_de_passe or "", u["sel"] if u else "00" * 16)["hash"]
    if not u or not u.get("actif", True) or not hmac.compare_digest(calcule, u["hash"]):
        return None
    with _VERROU:
        liste = _lire()
        for x in liste:
            if x["id"] == u["id"]:
                x["derniere_connexion"] = _maintenant()
        _ecrire(liste)
    return u


# ----------------------------------------------------------------------
# Droits de gestion des comptes
# ----------------------------------------------------------------------
def peut_gerer_role(acteur: Dict[str, Any], role: str) -> bool:
    """La Direction generale gere tous les comptes ; le Directeur des operations gere les Analystes."""
    if acteur.get("role") == DG:
        return role in ROLES
    if acteur.get("role") == DO:
        return role == ANALYSTE
    return False


def roles_attribuables(acteur: Dict[str, Any]) -> List[str]:
    return [r for r in ROLES if peut_gerer_role(acteur, r)]


def _dg_actifs(liste) -> int:
    return sum(1 for u in liste if u["role"] == DG and u.get("actif", True))


def creer(acteur: Optional[Dict[str, Any]], identifiant: str, nom: str, role: str, mot_de_passe: str) -> Dict[str, Any]:
    """Cree un compte. `acteur` None = creation du premier compte (Direction generale uniquement)."""
    if role not in ROLES:
        raise UtilisateurError("Rôle inconnu.")
    if acteur is not None and not peut_gerer_role(acteur, role):
        raise PermissionRefusee("Seule la Direction générale peut créer un compte "
                                f"« {ROLES[role]} ». Le Directeur des opérations crée les comptes Analyste.")
    identifiant = _normaliser_identifiant(identifiant)
    nom = (nom or "").strip()
    if not nom:
        raise UtilisateurError("Le nom de l'utilisateur est obligatoire.")
    _controler_mdp(mot_de_passe)
    with _VERROU:
        liste = _lire()
        if acteur is None and liste:
            raise PermissionRefusee("Le premier compte a déjà été créé : connectez-vous.")
        if acteur is None and role != DG:
            raise UtilisateurError("Le premier compte doit être celui de la Direction générale.")
        if any(u["identifiant"] == identifiant for u in liste):
            raise UtilisateurError(f"L'identifiant « {identifiant} » est déjà utilisé.")
        u = {"id": uuid.uuid4().hex[:12], "identifiant": identifiant, "nom": nom, "role": role, "actif": True,
             "version": 1, "cree_le": _maintenant(), "cree_par": acteur["id"] if acteur else "", **_hacher(mot_de_passe)}
        liste.append(u)
        _ecrire(liste)
    return public(u)


def modifier(acteur: Dict[str, Any], ident: str, changements: Dict[str, Any]) -> Dict[str, Any]:
    """Modifie nom, role, actif ou mot de passe d'un compte (selon les droits de l'acteur)."""
    with _VERROU:
        liste = _lire()
        u = next((x for x in liste if x["id"] == ident), None)
        if u is None:
            raise UtilisateurError("Utilisateur introuvable.")
        if not peut_gerer_role(acteur, u["role"]):
            raise PermissionRefusee("Vous ne pouvez pas modifier ce compte : la Direction générale gère les comptes "
                                    "Direction ; le Directeur des opérations gère les comptes Analyste.")
        nouveau_role = changements.get("role", u["role"])
        if nouveau_role != u["role"] and not peut_gerer_role(acteur, nouveau_role):
            raise PermissionRefusee(f"Vous ne pouvez pas attribuer le rôle « {ROLES.get(nouveau_role, nouveau_role)} ».")
        avant = dict(u)
        if "nom" in changements:
            nom = str(changements["nom"] or "").strip()
            if not nom:
                raise UtilisateurError("Le nom de l'utilisateur est obligatoire.")
            u["nom"] = nom
        u["role"] = nouveau_role
        if "actif" in changements:
            u["actif"] = bool(changements["actif"])
        if changements.get("mot_de_passe"):
            _controler_mdp(changements["mot_de_passe"])
            u.update(_hacher(changements["mot_de_passe"]))
        if _dg_actifs(liste) == 0:
            raise UtilisateurError("Il doit rester au moins un compte Direction générale actif.")
        if (u["role"], u.get("actif", True), u["hash"]) != (avant["role"], avant.get("actif", True), avant["hash"]):
            u["version"] = u.get("version", 1) + 1  # sessions ouvertes invalidees
        _ecrire(liste)
    return public(u)


def changer_mon_mot_de_passe(u: Dict[str, Any], ancien: str, nouveau: str):
    if not authentifier(u["identifiant"], ancien):
        raise UtilisateurError("Mot de passe actuel incorrect.")
    _controler_mdp(nouveau)
    with _VERROU:
        liste = _lire()
        for x in liste:
            if x["id"] == u["id"]:
                x.update(_hacher(nouveau))
                x["version"] = x.get("version", 1) + 1
        _ecrire(liste)


def initialiser_depuis_env() -> Optional[Dict[str, Any]]:
    """Cree le compte Direction generale depuis .env si aucun compte n'existe encore."""
    if not aucun_compte():
        return None
    mdp = os.environ.get("BEFA_DG_MOT_DE_PASSE") or os.environ.get("BEFA_MOT_DE_PASSE")
    if not mdp:
        return None
    identifiant = os.environ.get("BEFA_DG_IDENTIFIANT") or os.environ.get("BEFA_UTILISATEUR") or "dg"
    try:
        return creer(None, identifiant, os.environ.get("BEFA_DG_NOM") or "Direction générale", DG, mdp)
    except UtilisateurError:
        return None


# ----------------------------------------------------------------------
# Sessions (jeton signe)
# ----------------------------------------------------------------------
def _cle() -> bytes:
    chemin = os.path.join(dossier_donnees(), ".cle_session")
    try:
        with open(chemin, "rb") as f:
            cle = f.read()
        if len(cle) >= 32:
            return cle
    except FileNotFoundError:
        pass
    cle = secrets.token_bytes(32)
    with open(chemin, "wb") as f:
        f.write(cle)
    return cle


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def emettre_jeton(u: Dict[str, Any]) -> str:
    corps = _b64(json.dumps({"u": u["id"], "v": u.get("version", 1), "e": int(time.time()) + DUREE_SESSION}).encode())
    sig = _b64(hmac.new(_cle(), corps.encode(), hashlib.sha256).digest())
    return f"{corps}.{sig}"


def verifier_jeton(jeton: str) -> Optional[Dict[str, Any]]:
    try:
        corps, sig = (jeton or "").split(".", 1)
        attendu = _b64(hmac.new(_cle(), corps.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, attendu):
            return None
        data = json.loads(base64.urlsafe_b64decode(corps + "=" * (-len(corps) % 4)))
    except (ValueError, TypeError):
        return None
    if data.get("e", 0) < time.time():
        return None
    u = obtenir(data.get("u", ""))
    if not u or not u.get("actif", True) or u.get("version", 1) != data.get("v"):
        return None
    return u
