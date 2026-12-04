"""
Controle d'acces a l'application (cahier des charges 10.5).

Depuis la gestion des roles (Analyste, Directeur des operations, Direction generale),
chaque utilisateur se connecte avec son propre compte : cf. backend/auth.py
(sessions, routes) et befa/utilisateurs.py (comptes, mots de passe haches).

L'ancien couple BEFA_UTILISATEUR / BEFA_MOT_DE_PASSE du fichier .env, s'il est defini,
sert uniquement a creer le premier compte Direction generale (une seule fois).

En production, placer l'application derriere HTTPS (proxy inverse) pour que
les mots de passe, la session et les documents ne circulent jamais en clair.
"""
import logging

from starlette.middleware.base import BaseHTTPMiddleware

from backend.auth import Authentification
from befa import utilisateurs

journal = logging.getLogger("befa.securite")


class PagesFraiches(BaseHTTPMiddleware):
    """Les pages HTML ne sont pas mises en cache : apres une mise a jour, le navigateur charge la nouvelle version."""

    async def dispatch(self, request, call_next):
        reponse = await call_next(request)
        if request.url.path == "/" or request.url.path.endswith(".html"):
            reponse.headers["Cache-Control"] = "no-cache"
        return reponse


def installer(app):
    app.add_middleware(PagesFraiches)
    app.add_middleware(Authentification)
    try:
        if utilisateurs.initialiser_depuis_env():
            journal.warning("Compte Direction générale créé depuis le fichier .env.")
        elif utilisateurs.aucun_compte():
            journal.warning("Aucun compte utilisateur : créez le compte Direction générale sur la page de connexion.")
    except OSError as e:  # dossier de donnees inaccessible : signale, n'empeche pas le demarrage
        journal.error("Comptes utilisateurs illisibles : %s", e)
