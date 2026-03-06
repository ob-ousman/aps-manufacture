"""
Package solver — Moteur et utilitaires pour l'ordonnancement.
"""

from .moteur import MoteurOrdonnancement
from .gantt import afficher_gantt, afficher_planning_detaille
from .moteur_cpsat import MoteurOrdonnanCPSAT
from .cpsat.loader import ORTOOLS_AVAILABLE, BACKEND as CPSAT_BACKEND

__all__ = [
    "MoteurOrdonnancement",
    "MoteurOrdonnanCPSAT",
    "afficher_gantt", "afficher_planning_detaille",
    "ORTOOLS_AVAILABLE", "CPSAT_BACKEND",
]