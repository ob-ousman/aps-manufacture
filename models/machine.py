"""
Modèle Machine : ressource de production avec contraintes spécifiques.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from .quart import TypeQuart


class StatutMachine(Enum):
    DISPONIBLE  = "disponible"
    EN_PRODUCTION = "en_production"
    EN_PANNE    = "en_panne"
    ARRET_PLANIFIE = "arret_planifie"
    MAINTENANCE = "maintenance"


@dataclass
class SetupConfig:
    """
    Temps de setup (en minutes) entre deux OF sur la même machine.
    Peut varier selon le produit source et le produit cible (matrice de changement).
    """
    temps_defaut_min: int = 30   # Temps de setup par défaut en minutes

    # Matrice produit_source → produit_cible → durée (minutes)
    # Ex: {"PROD_A": {"PROD_B": 45, "PROD_C": 20}}
    matrice_changement: dict[str, dict[str, int]] = field(default_factory=dict)

    def get_temps_setup(self, produit_source: Optional[str],
                        produit_cible: str) -> int:
        """Retourne le temps de setup en minutes entre deux produits."""
        if produit_source is None:
            return 0  # Première production, pas de setup
        return (
            self.matrice_changement
            .get(produit_source, {})
            .get(produit_cible, self.temps_defaut_min)
        )


@dataclass
class Machine:
    """
    Représente une machine du parc industriel.

    Attributs clés :
    - vitesse_production : quantité produite par heure
    - arret_inter_quart  : si True, la machine s'arrête entre les quarts
    - quarts_autorises   : quarts sur lesquels la machine peut tourner
    - setup              : configuration des temps de changement
    """
    id: str
    nom: str
    type_machine: str                   # Ex: "fraiseuse", "tour CNC", "presse"
    vitesse_production: float           # Unités / heure

    # Gestion des quarts
    arret_inter_quart: bool = False
    quarts_autorises: list[TypeQuart] = field(
        default_factory=lambda: list(TypeQuart)
    )

    # Setup
    setup: SetupConfig = field(default_factory=SetupConfig)

    # État courant
    statut: StatutMachine = StatutMachine.DISPONIBLE
    dernier_produit_fabrique: Optional[str] = None  # Nom produit (pour calcul setup)

    # Cadences spécifiques par produit (override de vitesse_production)
    # Clé : nom_produit, Valeur : unités/heure
    # Exemple imprimerie : même presse, cadences différentes selon poses/feuille
    #   "ETI_SUPERMONT": 140000,   # 14 poses × 10 000 f/h
    #   "CETI_WORLDCOLA": 720000,  # 72 poses × 10 000 f/h
    vitesse_par_produit: dict = field(default_factory=dict)

    # Métadonnées
    description: str = ""
    tags: list[str] = field(default_factory=list)

    def temps_production_minutes(
        self, quantite: float, nom_produit: Optional[str] = None
    ) -> float:
        """
        Calcule le temps de production en minutes pour une quantité donnée.
        Si nom_produit est fourni et présent dans vitesse_par_produit,
        utilise la cadence spécifique (poses/feuille différentes selon produit).
        Sinon utilise vitesse_production par défaut.
        """
        if nom_produit and nom_produit in self.vitesse_par_produit:
            vitesse = self.vitesse_par_produit[nom_produit]
        else:
            vitesse = self.vitesse_production
        if vitesse <= 0:
            raise ValueError(f"Vitesse de production invalide pour {self.id}")
        return (quantite / vitesse) * 60

    def est_disponible(self) -> bool:
        return self.statut == StatutMachine.DISPONIBLE

    def peut_travailler_quart(self, type_quart: TypeQuart) -> bool:
        return type_quart in self.quarts_autorises

    def declarer_panne(self):
        self.statut = StatutMachine.EN_PANNE

    def declarer_disponible(self):
        self.statut = StatutMachine.DISPONIBLE

    def get_temps_setup(self, produit_cible: str) -> int:
        """Temps de setup depuis le dernier produit vers le produit cible."""
        return self.setup.get_temps_setup(self.dernier_produit_fabrique, produit_cible)

    def __repr__(self) -> str:
        return (f"Machine({self.id} | {self.nom} | "
                f"{self.vitesse_production} u/h | {self.statut.value})")