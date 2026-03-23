"""
solver/structures.py
Structures de données internes au moteur d'ordonnancement.
Séparées des modèles métier pour garder le solver indépendant.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional


class StatutTache(Enum):
    EN_ATTENTE  = "en_attente"
    PLANIFIEE   = "planifiée"
    EN_COURS    = "en_cours"
    TERMINEE    = "terminée"
    BLOQUEE     = "bloquée"     # Dépendances non satisfaites


@dataclass
class Tache:
    """
    Unité atomique de travail pour le solver.
    Une tâche = un lot d'un OF sur une opération donnée.

    Ex : OF-001 / Lot-2 / OP10  →  Fraiseuse CNC #1
         durée estimée : 120 min
    """
    id: str                          # "OF-001_lot1_op10"
    of_id: str
    lot_id: str
    numero_operation: int
    nom_operation: str

    # Ressources
    machines_compatibles: list[str]  # IDs machines éligibles
    machine_assignee: Optional[str] = None

    # Temps (en minutes depuis l'origine du planning)
    duree_min: int = 0               # Durée prod minimale (machine la plus rapide)
    setup_min: int = 0               # Setup avant cette tâche (machine préférée)
    duree_totale_min: int = 0        # duree_min + setup_min

    # Durée réelle par machine (prod + setup) — calculée pour chaque machine éligible
    # Clé : machine_id, Valeur : duree_prod + setup
    duree_par_machine: dict = field(default_factory=dict)

    # Fenêtre de planification
    debut_au_plus_tot: datetime = field(default_factory=datetime.now)
    deadline: Optional[datetime] = None

    # Résultat du solver
    debut_planifie: Optional[datetime] = None
    fin_planifiee: Optional[datetime] = None

    # Dépendances
    predecesseurs: list[str] = field(default_factory=list)  # IDs de tâches
    successeurs:   list[str] = field(default_factory=list)

    # Métadonnées
    poids_priorite: int = 0
    parallelisme_autorise: bool = False
    peut_chevaucher_quart: bool = True    # False = arret_inter_quart machine

    statut: StatutTache = StatutTache.EN_ATTENTE

    def __post_init__(self):
        self.duree_totale_min = self.duree_min + self.setup_min

    def est_prete(self, taches_terminees: set[str]) -> bool:
        """Vrai si tous les prédécesseurs sont terminés."""
        return all(p in taches_terminees for p in self.predecesseurs)

    def fin_estimee(self, debut: datetime) -> datetime:
        return debut + timedelta(minutes=self.duree_totale_min)

    def __repr__(self) -> str:
        debut_str = (self.debut_planifie.strftime('%d/%m %H:%M')
                     if self.debut_planifie else "?")
        return (f"Tache({self.id} | machine={self.machine_assignee} | "
                f"début={debut_str} | {self.duree_totale_min}min)")


@dataclass
class PlageDisponibilite:
    """
    Plage de temps pendant laquelle une machine est libre.
    Utilisée par le solver pour trouver le prochain créneau.
    """
    debut: datetime
    fin: datetime
    machine_id: str

    @property
    def duree_min(self) -> int:
        return int((self.fin - self.debut).total_seconds() / 60)

    def peut_accueillir(self, duree_necessaire_min: int) -> bool:
        return self.duree_min >= duree_necessaire_min


@dataclass
class ResultatPlanning:
    """
    Sortie complète du solver après ordonnancement.
    """
    taches: list[Tache] = field(default_factory=list)
    makespan_minutes: int = 0            # Durée totale du planning
    date_debut: Optional[datetime] = None
    date_fin: Optional[datetime] = None

    # Métriques qualité
    nb_of_en_retard: int = 0
    taux_utilisation_machines: dict[str, float] = field(default_factory=dict)
    retard_total_minutes: int = 0

    # Trace du solver
    temps_calcul_sec: float = 0.0
    iterations: int = 0
    strategie_utilisee: str = ""
    warnings: list[str] = field(default_factory=list)

    def taches_par_machine(self) -> dict[str, list[Tache]]:
        result: dict[str, list[Tache]] = {}
        for t in self.taches:
            if t.machine_assignee:
                result.setdefault(t.machine_assignee, []).append(t)
        # Trier par début planifié
        for mid in result:
            result[mid].sort(key=lambda t: t.debut_planifie or datetime.max)
        return result

    def taches_par_of(self) -> dict[str, list[Tache]]:
        result: dict[str, list[Tache]] = {}
        for t in self.taches:
            result.setdefault(t.of_id, []).append(t)
        return result

    def afficher_resume(self):
        print(f"\n{'─'*60}")
        print(f"  RÉSULTAT DU PLANNING")
        print(f"{'─'*60}")
        print(f"  Stratégie      : {self.strategie_utilisee}")
        print(f"  Makespan       : {self.makespan_minutes // 60}h "
              f"{self.makespan_minutes % 60}min")
        print(f"  OF en retard   : {self.nb_of_en_retard}")
        print(f"  Retard cumulé  : {self.retard_total_minutes // 60}h "
              f"{self.retard_total_minutes % 60}min")
        print(f"  Temps calcul   : {self.temps_calcul_sec:.3f}s")
        print(f"  Itérations     : {self.iterations}")

        print(f"\n  Utilisation machines :")
        for mid, taux in sorted(self.taux_utilisation_machines.items()):
            barre = "█" * int(taux / 5) + "░" * (20 - int(taux / 5))
            print(f"    {mid:<8} [{barre}] {taux:.1f}%")

        if self.warnings:
            print(f"\n  ⚠️  Avertissements :")
            for w in self.warnings:
                print(f"    {w}")
        print(f"{'─'*60}")