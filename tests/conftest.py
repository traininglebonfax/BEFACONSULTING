"""
Configuration commune des tests.

Les tests historiques appellent les routes sans se connecter : l'authentification y est
desactivee (utilisateur virtuel « Direction generale »). Les tests des roles et des droits
(tests/test_befa_acces.py) la reactivent explicitement.
"""
import os

os.environ.setdefault("BEFA_AUTH_DESACTIVEE_TESTS", "1")
