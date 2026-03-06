"""
models/alea.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Système complet de gestion des aléas de production.

Types d'aléas supportés :
  - Panne machine (durée estimée + durée réelle)
  - Maintenance préventive planifiée
  - Absence opérateur
  - Rupture matière
  - Rebut qualité (relance partielle d'un OF)
  - Arrêt technique (nettoyage, réglage, ...)

Chaque aléa génère une IndisponibilitéMachine qui bloque
un créneau dans le solver.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional
import uuid


# ══════════════════════════════════════════════════════════════
# TYPES D'ALÉAS
# ══════════════════════════════════════════════════════════════

class TypeAlea(Enum):
    PANNE_MACHINE        = "panne_machine"
    MAINTENANCE_PREVENTIVE = "maintenance_preventive"
    ABSENCE_OPERATEUR    = "absence_operateur"
    RUPTURE_MATIERE      = "rupture_matiere"
    REBUT_QUALITE        = "rebut_qualite"
    ARRET_TECHNIQUE      = "arret_technique"
    SOUS_CAPACITE        = "sous_capacite"    # machine tourne mais vitesse réduite


class StatutAlea(Enum):
    DECLARE    = "déclaré"       # Aléa signalé, impact en cours d'évaluation
    EN_COURS   = "en_cours"      # Aléa actif, machine/ressource indisponible
    RESOLU     = "résolu"        # Retour à la normale
    ANNULE     = "annulé"        # Fausse alerte


class SeveriteAlea(Enum):
    MINEURE  = 1    # Impact < 30 min, pas de replanification nécessaire
    MODEREE  = 2    # Impact 30 min – 4h, replanification locale
    MAJEURE  = 3    # Impact > 4h, replanification globale requise
    CRITIQUE = 4    # Arrêt total de la ligne, escalade immédiate


# ══════════════════════════════════════════════════════════════
# INDISPONIBILITÉ MACHINE (créneau bloqué)
# ══════════════════════════════════════════════════════════════

@dataclass
class IndisponibiliteMachine:
    """
    Représente un créneau pendant lequel une machine est indisponible.
    Injectée directement dans le solver comme contrainte temporelle.

    Exemples :
      - Panne FR-01 de 10h00 à 14h30 (estimation)
      - Maintenance TO-01 chaque lundi de 7h00 à 9h00
      - Nettoyage CT-01 en fin de quart (22h → 22h30)
    """
    id: str                     = field(default_factory=lambda: str(uuid.uuid4())[:8])
    machine_id: str             = ""
    debut: datetime             = field(default_factory=datetime.now)
    fin_estimee: datetime       = field(default_factory=datetime.now)
    fin_reelle: Optional[datetime] = None

    type_alea: TypeAlea         = TypeAlea.PANNE_MACHINE
    statut: StatutAlea          = StatutAlea.DECLARE
    severite: SeveriteAlea      = SeveriteAlea.MODEREE

    # Impact vitesse (0.0 = arrêt total, 0.5 = 50% vitesse, 1.0 = normal)
    facteur_vitesse: float      = 0.0

    description: str            = ""
    cree_par: str               = "système"
    cree_le: datetime           = field(default_factory=datetime.now)
    resolu_le: Optional[datetime] = None
    notes_resolution: str       = ""

    # Aléa lié à un OF spécifique (ex: rebut qualité)
    of_id_lie: Optional[str]    = None

    @property
    def duree_estimee_min(self) -> int:
        return int((self.fin_estimee - self.debut).total_seconds() / 60)

    @property
    def duree_reelle_min(self) -> Optional[int]:
        if self.fin_reelle:
            return int((self.fin_reelle - self.debut).total_seconds() / 60)
        return None

    @property
    def est_actif(self) -> bool:
        return self.statut == StatutAlea.EN_COURS

    @property
    def est_resolu(self) -> bool:
        return self.statut == StatutAlea.RESOLU

    @property
    def fin_effective(self) -> datetime:
        """Fin à utiliser pour les contraintes solver."""
        return self.fin_reelle or self.fin_estimee

    def chevauche(self, debut: datetime, fin: datetime) -> bool:
        """Vérifie si cet aléa chevauche une plage donnée."""
        return self.debut < fin and self.fin_effective > debut

    def resoudre(self, fin_reelle: Optional[datetime] = None, notes: str = ""):
        """Marque l'aléa comme résolu avec la fin réelle."""
        self.fin_reelle = fin_reelle or datetime.now()
        self.statut = StatutAlea.RESOLU
        self.resolu_le = datetime.now()
        self.notes_resolution = notes
        self.facteur_vitesse = 1.0

    def __repr__(self) -> str:
        fin_str = self.fin_estimee.strftime('%d/%m %H:%M')
        duree = self.duree_estimee_min
        return (f"Alea({self.type_alea.value} | {self.machine_id} | "
                f"{self.debut.strftime('%d/%m %H:%M')} → {fin_str} "
                f"[{duree}min] | {self.statut.value})")


# ══════════════════════════════════════════════════════════════
# REGISTRE DES ALÉAS
# ══════════════════════════════════════════════════════════════

@dataclass
class RegistreAleas:
    """
    Centralise tous les aléas du parc.
    Fournit les indisponibilités au solver via get_indisponibilites().
    """
    aleas: list[IndisponibiliteMachine] = field(default_factory=list)

    # ── Déclaration d'aléas ────────────────────────────────────────────────

    def declarer_panne(
        self,
        machine_id: str,
        duree_estimee_min: int,
        debut: Optional[datetime] = None,
        severite: SeveriteAlea = SeveriteAlea.MODEREE,
        description: str = "",
        cree_par: str = "opérateur",
    ) -> IndisponibiliteMachine:
        """
        Déclare une panne machine avec une durée estimée de réparation.

        Args:
            machine_id       : ID de la machine en panne
            duree_estimee_min: Durée estimée de la réparation en minutes
            debut            : Moment de la panne (défaut = maintenant)
            severite         : Niveau de sévérité
            description      : Description du problème
        """
        debut = debut or datetime.now()
        fin_estimee = debut + timedelta(minutes=duree_estimee_min)

        alea = IndisponibiliteMachine(
            machine_id=machine_id,
            debut=debut,
            fin_estimee=fin_estimee,
            type_alea=TypeAlea.PANNE_MACHINE,
            statut=StatutAlea.EN_COURS,
            severite=severite,
            facteur_vitesse=0.0,
            description=description,
            cree_par=cree_par,
        )
        self.aleas.append(alea)
        return alea

    def planifier_maintenance(
        self,
        machine_id: str,
        debut: datetime,
        duree_min: int,
        description: str = "Maintenance préventive",
        recurrente: bool = False,
        periodicite_jours: int = 7,
        nb_occurrences: int = 4,
    ) -> list[IndisponibiliteMachine]:
        """
        Planifie une maintenance préventive (optionnellement récurrente).
        """
        aleas_crees = []
        current_debut = debut

        occurrences = nb_occurrences if recurrente else 1
        for _ in range(occurrences):
            alea = IndisponibiliteMachine(
                machine_id=machine_id,
                debut=current_debut,
                fin_estimee=current_debut + timedelta(minutes=duree_min),
                type_alea=TypeAlea.MAINTENANCE_PREVENTIVE,
                statut=StatutAlea.DECLARE,
                severite=SeveriteAlea.MINEURE,
                facteur_vitesse=0.0,
                description=description,
                cree_par="planification",
            )
            self.aleas.append(alea)
            aleas_crees.append(alea)
            current_debut += timedelta(days=periodicite_jours)

        return aleas_crees

    def declarer_sous_capacite(
        self,
        machine_id: str,
        debut: datetime,
        duree_min: int,
        facteur_vitesse: float,
        description: str = "",
    ) -> IndisponibiliteMachine:
        """
        Déclare une réduction de capacité (machine tourne mais moins vite).
        Ex: outil usé → 70% de la vitesse nominale.
        """
        alea = IndisponibiliteMachine(
            machine_id=machine_id,
            debut=debut,
            fin_estimee=debut + timedelta(minutes=duree_min),
            type_alea=TypeAlea.SOUS_CAPACITE,
            statut=StatutAlea.EN_COURS,
            severite=SeveriteAlea.MINEURE,
            facteur_vitesse=max(0.0, min(1.0, facteur_vitesse)),
            description=description or f"Capacité réduite à {facteur_vitesse*100:.0f}%",
        )
        self.aleas.append(alea)
        return alea

    # ── Résolution ─────────────────────────────────────────────────────────

    def resoudre_alea(
        self,
        alea_id: str,
        fin_reelle: Optional[datetime] = None,
        notes: str = "",
    ) -> IndisponibiliteMachine:
        """Marque un aléa comme résolu avec sa fin réelle."""
        alea = self.get_alea(alea_id)
        alea.resoudre(fin_reelle=fin_reelle, notes=notes)
        return alea

    def resoudre_pannes_machine(
        self,
        machine_id: str,
        fin_reelle: Optional[datetime] = None,
        notes: str = "",
    ) -> list[IndisponibiliteMachine]:
        """Résout toutes les pannes actives d'une machine."""
        resolus = []
        for alea in self.aleas:
            if (alea.machine_id == machine_id
                    and alea.type_alea == TypeAlea.PANNE_MACHINE
                    and alea.est_actif):
                alea.resoudre(fin_reelle=fin_reelle, notes=notes)
                resolus.append(alea)
        return resolus

    # ── Requêtes pour le solver ────────────────────────────────────────────

    def get_indisponibilites(
        self,
        machine_id: str,
        depuis: Optional[datetime] = None,
        jusqu_a: Optional[datetime] = None,
    ) -> list[IndisponibiliteMachine]:
        """
        Retourne toutes les indisponibilités actives/déclarées d'une machine
        dans une fenêtre temporelle.
        Utilisé par le solver pour bloquer les créneaux.
        """
        depuis  = depuis  or datetime.min
        jusqu_a = jusqu_a or datetime.max

        return [
            a for a in self.aleas
            if a.machine_id == machine_id
            and a.statut in (StatutAlea.EN_COURS, StatutAlea.DECLARE)
            and a.chevauche(depuis, jusqu_a)
        ]

    def get_indisponibilites_toutes_machines(
        self,
        depuis: Optional[datetime] = None,
        jusqu_a: Optional[datetime] = None,
    ) -> dict[str, list[IndisponibiliteMachine]]:
        """Retourne les indisponibilités groupées par machine."""
        result: dict[str, list[IndisponibiliteMachine]] = {}
        for alea in self.aleas:
            if alea.statut in (StatutAlea.EN_COURS, StatutAlea.DECLARE):
                if depuis and jusqu_a and not alea.chevauche(depuis, jusqu_a):
                    continue
                result.setdefault(alea.machine_id, []).append(alea)
        return result

    def machine_disponible_a(
        self, machine_id: str, instant: datetime
    ) -> tuple[bool, Optional[IndisponibiliteMachine]]:
        """
        Vérifie si une machine est disponible à un instant donné.
        Retourne (disponible, aléa_bloquant_ou_None).
        """
        for alea in self.get_indisponibilites(machine_id):
            if alea.debut <= instant < alea.fin_effective:
                return False, alea
        return True, None

    def prochain_dispo_machine(
        self, machine_id: str, depuis: datetime
    ) -> datetime:
        """
        Retourne le premier instant auquel la machine est libre
        après `depuis`, en tenant compte de tous les aléas actifs.
        """
        candidat = depuis
        MAX_ITER = 50
        for _ in range(MAX_ITER):
            disponible, alea_bloquant = self.machine_disponible_a(machine_id, candidat)
            if disponible:
                return candidat
            # Sauter à la fin de l'aléa bloquant
            candidat = alea_bloquant.fin_effective
        return candidat  # Fallback

    # ── Accesseurs ────────────────────────────────────────────────────────

    def get_alea(self, alea_id: str) -> IndisponibiliteMachine:
        for a in self.aleas:
            if a.id == alea_id:
                return a
        raise KeyError(f"Aléa inconnu : {alea_id}")

    def aleas_actifs(self) -> list[IndisponibiliteMachine]:
        return [a for a in self.aleas if a.est_actif]

    def historique(self, machine_id: Optional[str] = None) -> list[IndisponibiliteMachine]:
        """Retourne les aléas résolus (historique)."""
        hist = [a for a in self.aleas if a.est_resolu]
        if machine_id:
            hist = [a for a in hist if a.machine_id == machine_id]
        return sorted(hist, key=lambda a: a.debut)

    # ── Statistiques ──────────────────────────────────────────────────────

    def taux_disponibilite(
        self,
        machine_id: str,
        fenetre_heures: int = 168,  # 1 semaine par défaut
    ) -> float:
        """
        Calcule le taux de disponibilité d'une machine sur une fenêtre.
        Retourne un pourcentage (0-100).
        """
        debut_fenetre = datetime.now() - timedelta(hours=fenetre_heures)
        fin_fenetre   = datetime.now()
        duree_fenetre = fenetre_heures * 60  # en minutes

        indispos = self.get_indisponibilites(
            machine_id, depuis=debut_fenetre, jusqu_a=fin_fenetre
        )
        minutes_indispo = sum(
            min(a.fin_effective, fin_fenetre) - max(a.debut, debut_fenetre)
            for a in indispos
            for _ in [None]  # trick pour avoir la durée
        )
        # Calcul correct
        total_indispo = 0
        for a in indispos:
            debut_eff = max(a.debut, debut_fenetre)
            fin_eff   = min(a.fin_effective, fin_fenetre)
            if fin_eff > debut_eff:
                total_indispo += (fin_eff - debut_eff).total_seconds() / 60

        return round(max(0.0, (1 - total_indispo / duree_fenetre) * 100), 1)

    def resume(self) -> None:
        """Affiche un résumé du registre des aléas."""
        print(f"\n  Registre des aléas : {len(self.aleas)} total")
        actifs  = self.aleas_actifs()
        resolus = self.historique()
        print(f"    En cours  : {len(actifs)}")
        print(f"    Résolus   : {len(resolus)}")
        for a in self.aleas:
            icone = {"en_cours": "🔴", "déclaré": "🟡",
                     "résolu": "✅", "annulé": "⬜"}.get(a.statut.value, "❓")
            print(f"    {icone} {a}")
