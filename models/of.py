"""
Ordre de Fabrication (OF) : unité centrale de la planification.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional
import uuid


class StatutOF(Enum):
    CREE          = "créé"           # OF saisi, pas encore planifié
    PLANIFIE      = "planifié"       # Intégré au planning
    EN_ATTENTE    = "en_attente"     # En file d'attente machine
    EN_COURS      = "en_cours"       # Production démarrée
    SUSPENDU      = "suspendu"       # Interrompu (panne, manque matière...)
    TERMINE       = "terminé"        # Production complète
    ANNULE        = "annulé"


class NiveauUrgence(Enum):
    NORMAL   = 1
    ELEVE    = 2
    URGENT   = 3
    CRITIQUE = 4    # Pénalités contractuelles, ligne client arrêtée...


@dataclass
class LotProduction:
    """
    Sous-division d'un OF en lots.
    Un OF de 1000 pièces peut être découpé en 4 lots de 250.
    Permet la production en parallèle sur machines identiques.
    """
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    quantite: float = 0.0
    machine_assignee: Optional[str] = None   # ID machine
    operation_assignee: Optional[int] = None # Numéro opération
    statut: str = "en_attente"
    debut_reel: Optional[datetime] = None
    fin_reelle: Optional[datetime] = None

    def __repr__(self) -> str:
        return f"Lot({self.id} | {self.quantite} u | machine: {self.machine_assignee})"


@dataclass
class OrdreFabrication:
    """
    OF — Ordre de Fabrication.

    Document central qui décrit QUOI produire, COMBIEN, et QUAND.
    Le COMMENT et LE SUR QUOI est défini par la GammeOperatoire associée.
    """
    # Identification
    id: str
    nom_produit: str
    gamme_id: str                        # Référence vers GammeOperatoire.id

    # Quantités
    quantite_cible: float
    taille_lot: float                    # Taille d'un lot unitaire
    unite: str = "pièce"

    # Dates souhaitées (exprimées par le client / le planificateur)
    date_lancement_souhaitee: Optional[datetime] = None
    date_fin_souhaitee: Optional[datetime] = None

    # Dates réelles (renseignées par le système)
    date_lancement_reelle: Optional[datetime] = None
    date_fin_reelle: Optional[datetime] = None

    # Priorité
    urgence: NiveauUrgence = NiveauUrgence.NORMAL
    client: str = ""
    reference_commande: str = ""

    # Statut & suivi
    statut: StatutOF = StatutOF.CREE
    quantite_produite: float = 0.0
    lots: list[LotProduction] = field(default_factory=list)

    # Contraintes spéciales
    machines_interdites: list[str] = field(default_factory=list)  # IDs
    machines_forcees: dict[int, str] = field(default_factory=dict)  # {num_op: machine_id}
    parallelisme_force: bool = False     # Forcer production en // même si non urgent

    # Métadonnées
    cree_le: datetime = field(default_factory=datetime.now)
    notes: str = ""

    # ── Propriétés calculées ────────────────────────────────────────────────

    @property
    def nb_lots(self) -> int:
        """Nombre de lots théoriques."""
        if self.taille_lot <= 0:
            raise ValueError("taille_lot doit être > 0")
        import math
        return math.ceil(self.quantite_cible / self.taille_lot)

    @property
    def quantite_restante(self) -> float:
        return max(0.0, self.quantite_cible - self.quantite_produite)

    @property
    def est_urgent(self) -> bool:
        return self.urgence in (NiveauUrgence.URGENT, NiveauUrgence.CRITIQUE)

    @property
    def en_retard(self) -> bool:
        """Vrai si la date de fin souhaitée est dépassée et l'OF n'est pas terminé."""
        if self.date_fin_souhaitee and self.statut != StatutOF.TERMINE:
            return datetime.now() > self.date_fin_souhaitee
        return False

    @property
    def taux_avancement(self) -> float:
        """Retourne un pourcentage 0-100."""
        if self.quantite_cible == 0:
            return 0.0
        return round((self.quantite_produite / self.quantite_cible) * 100, 1)

    @property
    def poids_priorite(self) -> int:
        """
        Score de priorité composite utilisé par le solver pour ordonnancer.
        Plus le score est élevé, plus l'OF est traité en premier.
        """
        score = self.urgence.value * 100

        # Bonus retard
        if self.en_retard:
            score += 500

        # Bonus urgence critique
        if self.urgence == NiveauUrgence.CRITIQUE:
            score += 1000

        # Bonus délai court (moins de 48h)
        if self.date_fin_souhaitee:
            delta_h = (self.date_fin_souhaitee - datetime.now()).total_seconds() / 3600
            if 0 < delta_h < 48:
                score += int(200 * (1 - delta_h / 48))

        return score

    # ── Actions ──────────────────────────────────────────────────────────────

    def generer_lots(self) -> list[LotProduction]:
        """Découpe l'OF en lots selon taille_lot."""
        self.lots = []
        restant = self.quantite_cible
        while restant > 0:
            qte_lot = min(self.taille_lot, restant)
            self.lots.append(LotProduction(quantite=qte_lot))
            restant -= qte_lot
        return self.lots

    def demarrer(self):
        self.statut = StatutOF.EN_COURS
        self.date_lancement_reelle = datetime.now()

    def terminer(self):
        self.statut = StatutOF.TERMINE
        self.date_fin_reelle = datetime.now()
        self.quantite_produite = self.quantite_cible

    def suspendre(self, note: str = ""):
        self.statut = StatutOF.SUSPENDU
        if note:
            self.notes += f"\n[{datetime.now().strftime('%d/%m %H:%M')}] SUSPENDU: {note}"

    def valider(self) -> list[str]:
        """
        Valide la cohérence de l'OF.
        Retourne une liste d'avertissements (vide = OK).
        """
        warnings = []

        if self.quantite_cible <= 0:
            warnings.append("❌ Quantité cible invalide (doit être > 0)")

        if self.taille_lot > self.quantite_cible:
            warnings.append(
                f"⚠️  Taille de lot ({self.taille_lot}) > quantité cible "
                f"({self.quantite_cible}) — 1 seul lot sera créé."
            )

        if self.date_lancement_souhaitee and self.date_fin_souhaitee:
            if self.date_fin_souhaitee <= self.date_lancement_souhaitee:
                warnings.append("❌ Date de fin antérieure ou égale à la date de lancement.")

        if self.date_fin_souhaitee and self.date_fin_souhaitee < datetime.now():
            warnings.append(
                f"⚠️  Date de fin souhaitée ({self.date_fin_souhaitee.strftime('%d/%m/%Y %H:%M')}) "
                "est déjà dépassée."
            )

        return warnings

    def __repr__(self) -> str:
        return (f"OF({self.id} | {self.nom_produit} | "
                f"{self.quantite_cible} {self.unite} | "
                f"{self.urgence.name} | {self.statut.value})")
