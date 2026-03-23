"""
solver/constructeur_taches.py
Traduit les modèles métier (OF + Gamme + Machine) en tâches
compréhensibles par le moteur d'ordonnancement.
"""

from __future__ import annotations
from datetime import datetime
from typing import TYPE_CHECKING
import math

from .structures import Tache

if TYPE_CHECKING:
    from models import ParcIndustriel, OrdreFabrication


class ConstructeurTaches:
    """
    Transforme un ensemble d'OF + leur gamme en liste de Taches.

    Règles appliquées :
    - Un lot d'OF donne une tâche par opération
    - Les tâches d'un même lot sont liées par des dépendances séquentielles
    - Si parallelisme_force ou urgence critique → on crée N tâches par opération
      (une par machine compatible) et on les rend mutuellement exclusives
    - Le setup est intégré à la durée de la tâche
    """

    def __init__(self, parc: "ParcIndustriel"):
        self.parc = parc

    def construire(self, of_ids: list[str] | None = None) -> list[Tache]:
        """
        Construit toutes les tâches pour les OF à planifier.
        Si of_ids est None, prend tous les OF en attente / suspendus.
        """
        taches: list[Tache] = []

        if of_ids is None:
            ofs = self.parc.of_a_planifier()
        else:
            ofs = [self.parc.get_of(oid) for oid in of_ids]

        for of in ofs:
            taches_of = self._construire_taches_of(of)
            taches.extend(taches_of)

        return taches

    def _construire_taches_of(self, of: "OrdreFabrication") -> list[Tache]:
        """Construit les tâches pour UN OF avec ses lots."""
        from models import NiveauUrgence

        taches: list[Tache] = []
        gamme = self.parc.get_gamme(of.gamme_id)

        # S'assurer que les lots sont générés
        if not of.lots:
            of.generer_lots()

        # Décider si on active le parallélisme
        use_parallelisme = (
            of.parallelisme_force or
            of.urgence in (NiveauUrgence.URGENT, NiveauUrgence.CRITIQUE)
        )

        for lot in of.lots:
            taches_lot: list[Tache] = []
            id_tache_precedente: str | None = None

            for op in sorted(gamme.operations, key=lambda o: o.numero):

                # Déterminer les machines éligibles
                if op.numero in of.machines_forcees:
                    # Machine imposée par l'OF
                    machines_eligibles = [of.machines_forcees[op.numero]]
                else:
                    machines_eligibles = [
                        mid for mid in op.machines_compatibles
                        if mid not in of.machines_interdites
                        and mid in self.parc.machines
                    ]

                if not machines_eligibles:
                    raise ValueError(
                        f"OF {of.id} / OP{op.numero} : "
                        "aucune machine éligible disponible."
                    )

                # Calcul des durées pour CHAQUE machine éligible
                durees_par_machine: dict[str, int] = {}
                setups_par_machine: dict[str, int] = {}
                for mid in machines_eligibles:
                    m = self.parc.get_machine(mid)
                    durees_par_machine[mid] = math.ceil(
                        m.temps_production_minutes(lot.quantite)
                    )
                    setups_par_machine[mid] = m.get_temps_setup(of.nom_produit)

                # duree_min = borne basse pour le solver (machine la plus rapide)
                duree_min_lb = min(durees_par_machine.values())
                # setup_min = setup de la machine la plus rapide (même logique)
                mid_rapide = min(durees_par_machine, key=durees_par_machine.get)
                setup_min = setups_par_machine[mid_rapide]

                # duree_par_machine stocke durée totale (prod + setup) par machine
                duree_par_machine_totale = {
                    mid: durees_par_machine[mid] + setups_par_machine[mid]
                    for mid in machines_eligibles
                }

                tache_id = f"{of.id}_{lot.id}_op{op.numero:02d}"

                tache = Tache(
                    id=tache_id,
                    of_id=of.id,
                    lot_id=lot.id,
                    numero_operation=op.numero,
                    nom_operation=op.nom,
                    machines_compatibles=machines_eligibles,
                    duree_min=duree_min_lb,
                    setup_min=setup_min,
                    duree_par_machine=duree_par_machine_totale,
                    debut_au_plus_tot=(
                        of.date_lancement_souhaitee or datetime.now()
                    ),
                    deadline=of.date_fin_souhaitee,
                    poids_priorite=of.poids_priorite,
                    parallelisme_autorise=(
                        op.parallelisme_autorise and use_parallelisme
                    ),
                    peut_chevaucher_quart=True,  # Sera affiné par machine choisie
                )

                # Lien séquentiel avec l'opération précédente du même lot
                if id_tache_precedente:
                    tache.predecesseurs.append(id_tache_precedente)
                    # Retrouver la tâche précédente pour mettre à jour ses successeurs
                    for t in taches_lot:
                        if t.id == id_tache_precedente:
                            t.successeurs.append(tache_id)

                taches_lot.append(tache)
                id_tache_precedente = tache_id

            taches.extend(taches_lot)

        return taches

    def _calculer_duree(
        self,
        quantite: float,
        machine_id: str,
        of: "OrdreFabrication",
    ) -> float:
        """Durée de production en minutes pour une quantité donnée sur une machine."""
        machine = self.parc.get_machine(machine_id)
        return machine.temps_production_minutes(quantite)

    def resume(self, taches: list[Tache]) -> None:
        """Affiche un résumé des tâches construites."""
        print(f"\n  {'─'*55}")
        print(f"  TÂCHES CONSTRUITES : {len(taches)}")
        print(f"  {'─'*55}")
        of_ids_vus = set()
        for t in taches:
            if t.of_id not in of_ids_vus:
                of_ids_vus.add(t.of_id)
                taches_of = [x for x in taches if x.of_id == t.of_id]
                print(f"\n  📋 {t.of_id} → {len(taches_of)} tâches")
            pred_str = f"  après: {t.predecesseurs[0]}" if t.predecesseurs else ""

            # Affichage durées : si plusieurs machines, montrer chacune
            if len(t.machines_compatibles) > 1 and t.duree_par_machine:
                durees_str = "  [" + " | ".join(
                    f"{mid}:{d}min" for mid, d in t.duree_par_machine.items()
                ) + "]"
            else:
                durees_str = (
                    f"  {t.duree_min:>4}min prod + {t.setup_min:>3}min setup"
                )

            print(
                f"    ├─ {t.id:<35}"
                f"{durees_str}"
                f"  machines: {t.machines_compatibles}"
                f"  {pred_str}"
            )