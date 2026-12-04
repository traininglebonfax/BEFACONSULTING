"""
Authentification par compte individuel et controle des droits (roles Analyste,
Directeur des operations, Direction generale : cf. befa/utilisateurs.py et befa/acces.py).

  Session         POST /api/auth/connexion            identifiant + mot de passe -> cookie de session
                  POST /api/auth/deconnexion
                  GET  /api/auth/moi                  utilisateur connecte et roles qu'il peut attribuer
                  GET  /api/auth/etat                 {premier_compte: bool} (page de connexion)
                  POST /api/auth/initialiser          creation du compte Direction generale (une seule fois)
                  POST /api/auth/mot-de-passe         changer son propre mot de passe
  Comptes         GET/POST /api/befa/utilisateurs     liste / creation (DG : tous ; DO : analystes)
                  PUT  /api/befa/utilisateurs/{id}    nom, role, actif, mot de passe
  Dossiers        GET  /api/befa/dossiers/{id}/droits droits de l'utilisateur sur le dossier
                  GET/PUT /api/befa/dossiers/{id}/acces    analystes assignes, autorisations d'export
                  PUT  /api/befa/dossiers/{id}/finances    honoraires et montant encaisse
                  POST /api/befa/dossiers/{id}/livrables   import des livrables finaux (direction)
  Pilotage        GET  /api/befa/tableau-de-bord      nombre de dossiers, documents generes, chiffre d'affaires

Toutes les pages et routes exigent une session, sauf la page de connexion, les ressources
statiques et /api/health. En production, servir l'application en HTTPS (proxy inverse) :
le cookie de session est alors marque « Secure ».
"""
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware

from befa import acces, stockage, utilisateurs as U

COOKIE = "befa_session"
LIBRES = ("/api/health", "/api/auth/connexion", "/api/auth/etat", "/api/auth/initialiser", "/connexion.html",
          "/favicon.ico")
PREFIXES_LIBRES = ("/assets/",)
# Desactivation de l'authentification : RESERVEE A LA SUITE DE TESTS (tests/conftest.py).
SANS_AUTH = "BEFA_AUTH_DESACTIVEE_TESTS"
SYSTEME = {"id": "systeme", "identifiant": "systeme", "nom": "Système (tests)", "role": U.DG, "actif": True}
journal = logging.getLogger("befa.auth")


def _sans_auth() -> bool:
    return os.environ.get(SANS_AUTH) == "1"


class Authentification(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        chemin = request.url.path
        if _sans_auth():
            request.state.utilisateur = SYSTEME
            return await call_next(request)
        u = U.verifier_jeton(request.cookies.get(COOKIE, ""))
        request.state.utilisateur = u
        if u is None and not (chemin in LIBRES or chemin.startswith(PREFIXES_LIBRES)):
            if chemin.startswith("/api/"):
                return JSONResponse({"detail": "Session expirée ou absente : reconnectez-vous."}, status_code=401)
            suite = chemin if chemin.endswith(".html") or chemin == "/" else "/"
            return RedirectResponse(f"/connexion.html?suite={suite}", status_code=303)
        reponse = await call_next(request)
        if chemin.startswith("/api/"):
            reponse.headers.setdefault("Cache-Control", "no-store")
        return reponse


# ----------------------------------------------------------------------
# Dependances et controles reutilises par les routes
# ----------------------------------------------------------------------
def utilisateur(request: Request) -> Dict[str, Any]:
    u = getattr(request.state, "utilisateur", None)
    if u is None:
        if _sans_auth():
            return SYSTEME
        raise HTTPException(status_code=401, detail="Session expirée ou absente : reconnectez-vous.")
    return u


def direction(u: Dict[str, Any] = Depends(utilisateur)) -> Dict[str, Any]:
    if not U.est_direction(u):
        raise HTTPException(status_code=403, detail="Action réservée au Directeur des opérations et à la "
                                                    "Direction générale.")
    return u


def controler_dossier(u: Dict[str, Any], ident: Optional[str], export: bool = False):
    """Refuse l'acces a un dossier non visible (404, sans reveler son existence) ou l'export non autorise (403)."""
    if ident:
        if not stockage._ID.match(ident):
            raise HTTPException(status_code=404, detail="Identifiant de dossier invalide.")
        if not acces.peut_voir(u, ident):
            raise HTTPException(status_code=404, detail="Dossier introuvable sur le serveur.")
    if export and not acces.peut_exporter(u, ident):
        raise HTTPException(status_code=403, detail="Génération et export réservés au Directeur des opérations et à "
                                                    "la Direction générale. Demandez-leur l'autorisation d'export "
                                                    "pour ce dossier.")


def _refus(e: U.UtilisateurError):
    raise HTTPException(status_code=403 if isinstance(e, U.PermissionRefusee) else 422, detail=str(e))


# ----------------------------------------------------------------------
# Session
# ----------------------------------------------------------------------
router_auth = APIRouter(prefix="/api/auth", tags=["Authentification"])
_ECHECS: Dict[str, List[float]] = {}
_VERROU = threading.Lock()
MAX_ECHECS, FENETRE = 5, 300  # 5 echecs en 5 minutes -> attente


def _limite(cle: str) -> bool:
    with _VERROU:
        recents = [t for t in _ECHECS.get(cle, []) if time.time() - t < FENETRE]
        _ECHECS[cle] = recents
        return len(recents) >= MAX_ECHECS


def _echec(cle: str):
    with _VERROU:
        _ECHECS.setdefault(cle, []).append(time.time())


def _ouvrir_session(request: Request, u: Dict[str, Any]) -> JSONResponse:
    rep = JSONResponse({"utilisateur": U.public(u)})
    rep.set_cookie(COOKIE, U.emettre_jeton(u), max_age=U.DUREE_SESSION, httponly=True, samesite="lax",
                   secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
                   path="/")
    return rep


@router_auth.get("/etat")
def etat():
    U.initialiser_depuis_env()
    return {"premier_compte": U.aucun_compte()}


@router_auth.post("/initialiser")
def initialiser(request: Request, corps: Dict[str, Any] = Body(...)):
    """Creation du premier compte (Direction generale), possible uniquement tant qu'aucun compte n'existe."""
    try:
        u = U.creer(None, corps.get("identifiant", ""), corps.get("nom", ""), U.DG, corps.get("mot_de_passe", ""))
    except U.UtilisateurError as e:
        _refus(e)
    journal.warning("Premier compte Direction générale créé : %s", u["identifiant"])
    return _ouvrir_session(request, U.obtenir(u["id"]))


@router_auth.post("/connexion")
def connexion(request: Request, corps: Dict[str, Any] = Body(...)):
    identifiant = str(corps.get("identifiant", "")).strip().lower()
    cle = f"{identifiant}|{request.client.host if request.client else ''}"
    if _limite(cle):
        raise HTTPException(status_code=429, detail="Trop de tentatives : réessayez dans quelques minutes.")
    u = U.authentifier(identifiant, str(corps.get("mot_de_passe", "")))
    if u is None:
        _echec(cle)
        raise HTTPException(status_code=401, detail="Identifiant ou mot de passe incorrect (ou compte désactivé).")
    return _ouvrir_session(request, u)


@router_auth.post("/deconnexion")
def deconnexion():
    rep = JSONResponse({"deconnecte": True})
    rep.delete_cookie(COOKIE, path="/")
    return rep


@router_auth.get("/moi")
def moi(u: Dict[str, Any] = Depends(utilisateur)):
    return {**U.public(u), "direction": U.est_direction(u), "roles_attribuables": U.roles_attribuables(u),
            "roles": U.ROLES}


@router_auth.post("/mot-de-passe")
def mot_de_passe(corps: Dict[str, Any] = Body(...), u: Dict[str, Any] = Depends(utilisateur)):
    try:
        U.changer_mon_mot_de_passe(u, corps.get("ancien", ""), corps.get("nouveau", ""))
    except U.UtilisateurError as e:
        _refus(e)
    rep = JSONResponse({"modifie": True, "detail": "Mot de passe modifié : reconnectez-vous."})
    rep.delete_cookie(COOKIE, path="/")
    return rep


# ----------------------------------------------------------------------
# Comptes, droits par dossier, tableau de bord
# ----------------------------------------------------------------------
router = APIRouter(prefix="/api/befa", tags=["Utilisateurs et accès"])


@router.get("/utilisateurs")
def lister_utilisateurs(u: Dict[str, Any] = Depends(direction)):
    return {"utilisateurs": U.lister(), "roles": U.ROLES, "roles_attribuables": U.roles_attribuables(u)}


@router.post("/utilisateurs")
def creer_utilisateur(corps: Dict[str, Any] = Body(...), u: Dict[str, Any] = Depends(direction)):
    try:
        return U.creer(u, corps.get("identifiant", ""), corps.get("nom", ""), corps.get("role", ""),
                       corps.get("mot_de_passe", ""))
    except U.UtilisateurError as e:
        _refus(e)


@router.put("/utilisateurs/{ident}")
def modifier_utilisateur(ident: str, corps: Dict[str, Any] = Body(...), u: Dict[str, Any] = Depends(direction)):
    changements = {k: corps[k] for k in ("nom", "role", "actif", "mot_de_passe") if k in corps}
    if ident == u["id"] and ("role" in changements and changements["role"] != u["role"]
                             or changements.get("actif") is False):
        raise HTTPException(status_code=422, detail="Vous ne pouvez pas changer votre propre rôle ni désactiver "
                                                    "votre propre compte.")
    try:
        return U.modifier(u, ident, changements)
    except U.UtilisateurError as e:
        _refus(e)


@router.get("/dossiers/{ident}/droits")
def droits_dossier(ident: str, u: Dict[str, Any] = Depends(utilisateur)):
    controler_dossier(u, ident)
    return acces.droits(u, ident)


@router.get("/dossiers/{ident}/acces")
def lire_acces(ident: str, u: Dict[str, Any] = Depends(direction)):
    controler_dossier(u, ident)
    return acces.lire(ident)


@router.put("/dossiers/{ident}/acces")
def ecrire_acces(ident: str, corps: Dict[str, Any] = Body(...), u: Dict[str, Any] = Depends(direction)):
    try:
        return acces.definir_acces(ident, corps.get("analystes") or [], corps.get("export") or [])
    except stockage.StockageError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except U.UtilisateurError as e:
        _refus(e)


@router.put("/dossiers/{ident}/finances")
def ecrire_finances(ident: str, corps: Dict[str, Any] = Body(...), u: Dict[str, Any] = Depends(direction)):
    try:
        return acces.definir_finances(ident, corps.get("honoraires"), corps.get("encaisse"), u)
    except stockage.StockageError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except U.UtilisateurError as e:
        _refus(e)


@router.post("/dossiers/{ident}/livrables")
async def importer_livrables(ident: str, fichiers: List[UploadFile] = File(...), titre: str = Form(""),
                             u: Dict[str, Any] = Depends(direction)):
    """Livrables finaux (Business Plan signe, contrat definitif...) importes par la direction."""
    lus = []
    for f in fichiers:
        contenu = await f.read()
        if len(contenu) > 50 * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"{f.filename} : fichier trop volumineux (50 Mo maximum).")
        if contenu:
            lus.append((f.filename or "livrable", contenu))
    if not lus:
        raise HTTPException(status_code=422, detail="Choisissez au moins un fichier non vide.")
    try:
        version = stockage.archiver_livrables(ident, lus, {"titre": titre.strip() or "Livrable", "par": u["nom"]})
    except stockage.StockageError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"version": version, "fichiers": [n for n, _ in lus]}


@router.get("/tableau-de-bord")
def tableau_de_bord(annee: str = "", u: Dict[str, Any] = Depends(direction)):
    return acces.tableau_de_bord(annee.strip() or None)
