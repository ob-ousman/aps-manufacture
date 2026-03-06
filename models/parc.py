"""
ParcIndustriel : registre central des machines, gammes et OF.
Point d'entrée unique pour accéder aux ressources de production.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .machine import Machine, StatutMachine
from .gamme import GammeOperatoire, Operation
from .of import OrdreFabrication, StatutOF, NiveauUrgence
from .quart import CalendrierProduction, TypeQuart
from .alea import RegistreAleas, IndisponibiliteMachine, TypeAlea, SeveriteAlea


@dataclass
class ParcIndustriel:
    """
    Registre central : toutes les entités du parc de production.
    Sert de contexte partagé entre le solver, le LLM et l'interface.
    """
    nom: str = "Parc Industriel"

    machines: dict[str, Machine] = field(default_factory=dict)
    gammes: dict[str, GammeOperatoire] = field(default_factory=dict)
    ordres_fabrication: dict[str, OrdreFabrication] = field(default_factory=dict)

    calendrier: Optional[CalendrierProduction] = None
    registre_aleas: RegistreAleas = field(default_factory=RegistreAleas)

    # ── Machines ─────────────────────────────────────────────────────────────

    def ajouter_machine(self, machine: Machine):
        if machine.id in self.machines:
            raise ValueError(f"Machine {machine.id} déjà enregistrée.")
        self.machines[machine.id] = machine

    def get_machine(self, machine_id: str) -> Machine:
        if machine_id not in self.machines:
            raise KeyError(f"Machine inconnue : {machine_id}")
        return self.machines[machine_id]

    def machines_disponibles(self) -> list[Machine]:
        return [m for m in self.machines.values() if m.est_disponible()]

    def machines_par_type(self, type_machine: str) -> list[Machine]:
        return [m for m in self.machines.values()
                if m.type_machine == type_machine]

    def machines_compatibles_operation(self, operation: Operation) -> list[Machine]:
        """Retourne les machines disponibles pour une opération donnée."""
        machines = []
        for mid in operation.machines_compatibles:
            if mid in self.machines:
                m = self.machines[mid]
                if m.est_disponible():
                    machines.append(m)
        return machines

    # ── Gammes ───────────────────────────────────────────────────────────────

    def ajouter_gamme(self, gamme: GammeOperatoire):
        if gamme.id in self.gammes:
            raise ValueError(f"Gamme {gamme.id} déjà enregistrée.")
        self.gammes[gamme.id] = gamme

    def get_gamme(self, gamme_id: str) -> GammeOperatoire:
        if gamme_id not in self.gammes:
            raise KeyError(f"Gamme inconnue : {gamme_id}")
        return self.gammes[gamme_id]

    def get_gamme_produit(self, nom_produit: str) -> Optional[GammeOperatoire]:
        """Retourne la gamme active d'un produit."""
        for gamme in self.gammes.values():
            if gamme.nom_produit == nom_produit and gamme.actif:
                return gamme
        return None

    # ── Ordres de Fabrication ─────────────────────────────────────────────────

    def ajouter_of(self, of: OrdreFabrication) -> list[str]:
        """Ajoute un OF après validation. Retourne les warnings."""
        warnings = of.valider()
        erreurs = [w for w in warnings if w.startswith("❌")]
        if erreurs:
            raise ValueError(f"OF invalide :\n" + "\n".join(erreurs))

        if of.gamme_id not in self.gammes:
            raise KeyError(f"Gamme {of.gamme_id} introuvable pour l'OF {of.id}")

        self.ordres_fabrication[of.id] = of
        of.generer_lots()
        return warnings  # retourne les avertissements non bloquants

    def get_of(self, of_id: str) -> OrdreFabrication:
        if of_id not in self.ordres_fabrication:
            raise KeyError(f"OF inconnu : {of_id}")
        return self.ordres_fabrication[of_id]

    def of_a_planifier(self) -> list[OrdreFabrication]:
        """OF en attente de planification, triés par priorité décroissante."""
        of_list = [
            of for of in self.ordres_fabrication.values()
            if of.statut in (StatutOF.CREE, StatutOF.SUSPENDU)
        ]
        return sorted(of_list, key=lambda o: o.poids_priorite, reverse=True)

    def of_urgents(self) -> list[OrdreFabrication]:
        return [of for of in self.ordres_fabrication.values() if of.est_urgent]

    # ── Événements / Aléas ───────────────────────────────────────────────────

    def declarer_panne(
        self,
        machine_id: str,
        duree_estimee_min: int = 120,
        note: str = "",
        severite: SeveriteAlea = SeveriteAlea.MODEREE,
        debut: Optional[datetime] = None,
    ) -> tuple[IndisponibiliteMachine, list[str]]:
        """
        Déclare une panne machine avec durée estimée de réparation.

        Args:
            machine_id        : ID de la machine en panne
            duree_estimee_min : Durée estimée de la réparation (minutes)
            note              : Description du problème
            severite          : Niveau de sévérité
            debut             : Moment de la panne (défaut = maintenant)

        Returns:
            (alea_cree, liste_of_impactes)
        """
        from datetime import datetime as dt
        machine = self.get_machine(machine_id)
        machine.declarer_panne()

        # Enregistrer l'aléa dans le registre
        alea = self.registre_aleas.declarer_panne(
            machine_id=machine_id,
            duree_estimee_min=duree_estimee_min,
            debut=debut or dt.now(),
            severite=severite,
            description=note,
        )

        # Identifier les OF impactés (en cours sur cette machine)
        of_impactes = []
        for of in self.ordres_fabrication.values():
            if of.statut == StatutOF.EN_COURS:
                gamme = self.get_gamme(of.gamme_id)
                for op in gamme.operations:
                    if machine_id in op.machines_compatibles:
                        of.suspendre(f"Panne machine {machine_id} — {note}")
                        of_impactes.append(of.id)
                        break

        return alea, of_impactes

    def resoudre_panne(
        self,
        machine_id: str,
        fin_reelle: Optional[datetime] = None,
        notes: str = "",
    ) -> list[IndisponibiliteMachine]:
        """
        Signale la fin de la panne : machine de nouveau disponible.
        Retourne les aléas résolus.
        """
        machine = self.get_machine(machine_id)
        machine.declarer_disponible()
        resolus = self.registre_aleas.resoudre_pannes_machine(
            machine_id=machine_id,
            fin_reelle=fin_reelle,
            notes=notes,
        )
        return resolus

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
        """Planifie une ou plusieurs maintenances préventives."""
        return self.registre_aleas.planifier_maintenance(
            machine_id=machine_id,
            debut=debut,
            duree_min=duree_min,
            description=description,
            recurrente=recurrente,
            periodicite_jours=periodicite_jours,
            nb_occurrences=nb_occurrences,
        )

    # ── Diagnostic / Tableau de bord ─────────────────────────────────────────

    def etat_parc(self) -> dict:
        """Retourne un snapshot de l'état courant du parc."""
        machines_par_statut = {}
        for m in self.machines.values():
            statut = m.statut.value
            machines_par_statut[statut] = machines_par_statut.get(statut, 0) + 1

        of_par_statut = {}
        for of in self.ordres_fabrication.values():
            statut = of.statut.value
            of_par_statut[statut] = of_par_statut.get(statut, 0) + 1

        return {
            "nb_machines_total": len(self.machines),
            "machines_par_statut": machines_par_statut,
            "nb_of_total": len(self.ordres_fabrication),
            "of_par_statut": of_par_statut,
            "nb_of_urgents": len(self.of_urgents()),
            "nb_of_en_retard": sum(1 for of in self.ordres_fabrication.values() if of.en_retard),
        }

    def __repr__(self) -> str:
        return (f"ParcIndustriel({self.nom} | "
                f"{len(self.machines)} machines | "
                f"{len(self.ordres_fabrication)} OF)")
