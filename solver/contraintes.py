"""
solver/contraintes.py
Vérificateur de contraintes : valide qu'une affectation respecte
toutes les règles avant de l'accepter.
"""

from __future__ import annotations
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .structures import Tache
    from models import Machine, CalendrierProduction, TypeQuart


class VérificateurContraintes:
    """
    Vérifie toutes les contraintes avant d'affecter une tâche
    à une machine et un créneau.

    Chaque méthode retourne (valide: bool, raison: str).
    """

    def __init__(self, calendrier: "CalendrierProduction"):
        self.calendrier = calendrier

    # ── Contrainte 1 : Disponibilité machine ─────────────────────────────────

    def machine_disponible(
        self,
        machine: "Machine",
        debut: datetime,
        fin: datetime,
        planning_existant: dict[str, list[tuple[datetime, datetime]]]
    ) -> tuple[bool, str]:
        """
        Vérifie qu'une machine n'est pas déjà occupée sur [debut, fin].
        planning_existant : {machine_id: [(debut, fin), ...]}
        """
        from models import StatutMachine
        if machine.statut == StatutMachine.EN_PANNE:
            return False, f"Machine {machine.id} en panne"

        for (t_debut, t_fin) in planning_existant.get(machine.id, []):
            # Chevauchement si les intervalles se croisent
            if debut < t_fin and fin > t_debut:
                return False, (
                    f"Conflit sur {machine.id} : "
                    f"[{t_debut.strftime('%H:%M')}-{t_fin.strftime('%H:%M')}]"
                    f" ↔ [{debut.strftime('%H:%M')}-{fin.strftime('%H:%M')}]"
                )
        return True, "OK"

    # ── Contrainte 2 : Quart de travail ──────────────────────────────────────

    def respecte_quart(
        self,
        machine: "Machine",
        debut: datetime,
        fin: datetime,
    ) -> tuple[bool, str]:
        """
        Si la machine a arret_inter_quart=True, la tâche ne doit pas
        enjamber deux quarts différents.
        """
        if not machine.arret_inter_quart:
            return True, "OK"

        quart_debut = self.calendrier.quart_pour_datetime(debut)
        quart_fin   = self.calendrier.quart_pour_datetime(fin - timedelta(minutes=1))

        if quart_debut is None:
            return False, f"Aucun quart actif à {debut.strftime('%d/%m %H:%M')}"

        if quart_fin is None or quart_debut.debut != quart_fin.debut:
            return False, (
                f"La tâche enjambe deux quarts sur {machine.id} : "
                f"{debut.strftime('%H:%M')} → {fin.strftime('%H:%M')}"
            )

        return True, "OK"

    # ── Contrainte 3 : Machine autorisée pour le quart ───────────────────────

    def machine_autorisee_quart(
        self,
        machine: "Machine",
        debut: datetime,
    ) -> tuple[bool, str]:
        """Vérifie que la machine peut travailler sur le quart du début."""
        quart = self.calendrier.quart_pour_datetime(debut)
        if quart is None:
            return False, f"Pas de quart défini à {debut.strftime('%d/%m %H:%M')}"

        if not machine.peut_travailler_quart(quart.type_quart):
            return False, (
                f"Machine {machine.id} non autorisée sur quart "
                f"{quart.type_quart.value}"
            )
        return True, "OK"

    # ── Contrainte 4 : Respect des prédécesseurs ─────────────────────────────

    def predecesseurs_termines(
        self,
        tache: "Tache",
        fin_par_tache: dict[str, datetime],
    ) -> tuple[bool, str]:
        """Vérifie que tous les prédécesseurs sont planifiés et terminés avant debut."""
        for pred_id in tache.predecesseurs:
            if pred_id not in fin_par_tache:
                return False, f"Prédécesseur {pred_id} non encore planifié"
            fin_pred = fin_par_tache[pred_id]
            if tache.debut_planifie and tache.debut_planifie < fin_pred:
                return False, (
                    f"Début ({tache.debut_planifie.strftime('%H:%M')}) "
                    f"< fin prédécesseur {pred_id} "
                    f"({fin_pred.strftime('%H:%M')})"
                )
        return True, "OK"

    # ── Contrainte 5 : Deadline ───────────────────────────────────────────────

    def respecte_deadline(
        self,
        tache: "Tache",
        fin_prevue: datetime,
        strict: bool = False,
    ) -> tuple[bool, str]:
        """
        Vérifie si la tâche se termine avant sa deadline.
        strict=True → bloque l'affectation si dépassement.
        strict=False → avertissement seulement.
        """
        if tache.deadline and fin_prevue > tache.deadline:
            retard = int((fin_prevue - tache.deadline).total_seconds() / 60)
            msg = (f"Retard de {retard}min sur {tache.of_id} "
                   f"(deadline: {tache.deadline.strftime('%d/%m %H:%M')})")
            if strict:
                return False, msg
            return True, f"⚠️ {msg}"  # valide mais avec warning
        return True, "OK"

    # ── Contrainte 6 : Machine compatible avec l'opération ───────────────────

    def machine_compatible(
        self,
        machine: "Machine",
        tache: "Tache",
    ) -> tuple[bool, str]:
        if machine.id not in tache.machines_compatibles:
            return False, (
                f"Machine {machine.id} incompatible avec "
                f"opération {tache.numero_operation}"
            )
        return True, "OK"

    # ── Vérification globale ─────────────────────────────────────────────────

    def valider_affectation(
        self,
        tache: "Tache",
        machine: "Machine",
        debut: datetime,
        fin: datetime,
        planning_existant: dict[str, list[tuple[datetime, datetime]]],
        fin_par_tache: dict[str, datetime],
    ) -> tuple[bool, list[str]]:
        """
        Vérifie toutes les contraintes d'un coup.
        Retourne (valide, [messages]).
        """
        messages = []
        valide = True

        checks = [
            self.machine_compatible(machine, tache),
            self.machine_disponible(machine, debut, fin, planning_existant),
            self.machine_autorisee_quart(machine, debut),
            self.respecte_quart(machine, debut, fin),
            self.respecte_deadline(tache, fin, strict=False),
        ]

        for ok, msg in checks:
            if not ok:
                valide = False
                messages.append(f"❌ {msg}")
            elif msg.startswith("⚠️"):
                messages.append(msg)

        return valide, messages
