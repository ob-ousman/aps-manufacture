"""
api/state.py
État global de l'application — singleton partagé entre tous les routers.
Contient le parc, le dernier résultat de planning, et l'agent ARIA.
"""

import threading
from typing import Optional
from data.parc_defaut import construire_parc, creer_ofs   # parc par défaut
from solver.structures import ResultatPlanning


class AppState:
    """
    Singleton d'état partagé par tous les routers via app.state.aps.

    Thread-safety : un Lock protège les opérations de modification
    du parc et du résultat (le solver tourne en background thread).
    """

    def __init__(self):
        self._lock = threading.Lock()

        # Parc industriel (initialisé avec le parc de démo)
        self.parc = construire_parc()
        creer_ofs(self.parc)

        # Dernier résultat du solver
        self.dernier_resultat: Optional[ResultatPlanning] = None

        # Agent ARIA (lazy init — uniquement si clé API présente)
        self._agent = None
        self._planning_en_cours = False

    # ── Accès thread-safe ─────────────────────────────────────

    def with_lock(self, fn):
        with self._lock:
            return fn()

    # ── Agent ARIA ────────────────────────────────────────────

    @property
    def agent(self):
        if self._agent is None:
            from llm import AgentPlanification
            self._agent = AgentPlanification(self.parc)
        return self._agent

    def reset_agent(self):
        self._agent = None

    # ── Planning ──────────────────────────────────────────────

    @property
    def planning_en_cours(self) -> bool:
        return self._planning_en_cours

    def set_planning_en_cours(self, val: bool):
        self._planning_en_cours = val