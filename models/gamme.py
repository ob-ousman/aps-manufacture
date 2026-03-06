"""
Gamme opératoire : séquence d'opérations pour fabriquer un produit.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class TypeOperation(Enum):
    USINAGE        = "usinage"
    ASSEMBLAGE     = "assemblage"
    CONTROLE       = "controle"
    TRAITEMENT     = "traitement_surface"
    CONDITIONNEMENT = "conditionnement"
    AUTRE          = "autre"


@dataclass
class Operation:
    """
    Une opération = une étape de la gamme sur une machine dédiée.

    Exemple :
      OP10 → Fraiseuse CNC  (usinage ébauche)
      OP20 → Tour CN        (tournage finition)
      OP30 → Table contrôle (vérification cotes)
    """
    numero: int                         # OP10, OP20, OP30... (multiple de 10)
    nom: str
    type_op: TypeOperation

    # Machines pouvant réaliser cette opération (au moins une requise)
    # Ordre de priorité : machine[0] est préférée
    machines_compatibles: list[str]     # Liste d'IDs de machines

    # Temps opératoire de base (en minutes pour 1 unité)
    # La vitesse réelle sera celle de la machine choisie
    temps_unitaire_base_min: float = 0.0

    # Autoriser la production en parallèle sur machines identiques (urgence)
    parallelisme_autorise: bool = False

    # Opération bloquante : doit être terminée avant de lancer la suivante
    bloquante: bool = True

    # Chevauchement autorisé avec l'opération précédente (overlap %)
    # Ex: 0.5 → peut démarrer quand 50% de l'op précédente est terminée
    overlap_precedent: float = 0.0      # 0.0 = pas de chevauchement

    description: str = ""
    notes_qualite: str = ""

    def __post_init__(self):
        if not self.machines_compatibles:
            raise ValueError(
                f"L'opération {self.numero}-{self.nom} doit avoir "
                "au moins une machine compatible."
            )
        if not 0.0 <= self.overlap_precedent <= 1.0:
            raise ValueError("overlap_precedent doit être entre 0.0 et 1.0")

    def machine_preferee(self) -> str:
        return self.machines_compatibles[0]

    def __repr__(self) -> str:
        return (f"OP{self.numero:02d} | {self.nom} | "
                f"machines: {self.machines_compatibles}")


@dataclass
class GammeOperatoire:
    """
    Gamme opératoire d'un produit : séquence ordonnée d'opérations.

    La gamme est propre à un produit et définit :
    - L'enchaînement des opérations
    - Les ressources nécessaires
    - Les contraintes de séquencement
    """
    id: str
    nom_produit: str
    version: str = "v1"
    operations: list[Operation] = field(default_factory=list)
    description: str = ""
    actif: bool = True

    def __post_init__(self):
        self._valider_sequence()

    def _valider_sequence(self):
        """Vérifie que les numéros d'opérations sont uniques et croissants."""
        numeros = [op.numero for op in self.operations]
        if len(numeros) != len(set(numeros)):
            raise ValueError(f"Gamme {self.id} : numéros d'opérations dupliqués.")
        if numeros != sorted(numeros):
            raise ValueError(f"Gamme {self.id} : opérations non ordonnées.")

    def ajouter_operation(self, op: Operation):
        self.operations.append(op)
        self._valider_sequence()

    def get_operation(self, numero: int) -> Optional[Operation]:
        return next((op for op in self.operations if op.numero == numero), None)

    def get_operation_suivante(self, numero: int) -> Optional[Operation]:
        ops_triees = sorted(self.operations, key=lambda o: o.numero)
        for i, op in enumerate(ops_triees):
            if op.numero == numero and i + 1 < len(ops_triees):
                return ops_triees[i + 1]
        return None

    def machines_requises(self) -> set[str]:
        """Retourne l'ensemble des IDs de machines utilisées dans la gamme."""
        machines = set()
        for op in self.operations:
            machines.update(op.machines_compatibles)
        return machines

    def nb_operations(self) -> int:
        return len(self.operations)

    def __repr__(self) -> str:
        return (f"Gamme({self.id} | {self.nom_produit} v{self.version} | "
                f"{self.nb_operations()} opérations)")
