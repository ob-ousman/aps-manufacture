"""
solver/moteur_cpsat.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Moteur d'ordonnancement CP-SAT.

Remplace MoteurOrdonnancement (heuristique) par une résolution
exacte via programmation par contraintes.

API identique à MoteurOrdonnancement :
    moteur = MoteurOrdonnanCPSAT(parc, horizon_heures=72)
    resultat = moteur.planifier()

Le ResultatPlanning retourné est compatible avec toute la
chaîne existante (Gantt, LLM, aléas...).
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
import time
from datetime import datetime, timedelta
from typing import Optional

from .structures import Tache, StatutTache, ResultatPlanning
from .constructeur_taches import ConstructeurTaches
from .cpsat.modele import ModeleCPSAT
from .cpsat.loader import FEASIBLE, OPTIMAL


class MoteurOrdonnanCPSAT:
    """
    Ordonnanceur CP-SAT.

    Paramètres :
        parc            : ParcIndustriel
        horizon_heures  : fenêtre de planification en heures
        timeout_sec     : limite de temps du solver CP-SAT
        nb_workers      : nombre de threads (OR-Tools uniquement)
        log_solver      : afficher la trace du solver
        fallback_heuristique : si CP-SAT échoue → bascule sur le heuristique
    """

    def __init__(
        self,
        parc,
        horizon_heures: int = 72,
        timeout_sec: float = 60.0,
        nb_workers: int = 4,
        log_solver: bool = False,
        fallback_heuristique: bool = True,
    ):
        self.parc                 = parc
        self.horizon_heures       = horizon_heures
        self.timeout_sec          = timeout_sec
        self.nb_workers           = nb_workers
        self.log_solver           = log_solver
        self.fallback_heuristique = fallback_heuristique

        self.origine = datetime.now()
        self.horizon = self.origine + timedelta(hours=horizon_heures)
        self._constructeur = ConstructeurTaches(parc)

    # ══════════════════════════════════════════════════════════
    # POINT D'ENTRÉE
    # ══════════════════════════════════════════════════════════

    def planifier(self, of_ids: list[str] | None = None) -> ResultatPlanning:
        t_start = time.perf_counter()

        print("\n  🔧 Construction des tâches (CP-SAT)...")
        taches = self._constructeur.construire(of_ids)
        self._constructeur.resume(taches)

        print(f"\n  🧩 Construction du modèle CP-SAT ({len(taches)} tâches)...")
        modele = ModeleCPSAT(
            parc=self.parc,
            taches=taches,
            origine=self.origine,
            horizon_min=self.horizon_heures * 60,
            timeout_sec=self.timeout_sec,
            nb_workers=self.nb_workers,
            log_solver=self.log_solver,
        )
        modele.construire()

        print(f"  ⚙️  Résolution CP-SAT (timeout={self.timeout_sec}s)...")
        resultat_cpsat = modele.resoudre()
        resultat_cpsat.afficher_resume(taches)

        if not resultat_cpsat.est_faisable:
            print("  ⚠️  CP-SAT : solution infaisable détectée.")
            if self.fallback_heuristique:
                print("  🔄 Bascule sur le solver heuristique...")
                return self._fallback(taches, t_start)

        # Convertir le résultat CP-SAT en ResultatPlanning standard
        planning = self._convertir_resultat(taches, resultat_cpsat, t_start)
        return planning

    # ══════════════════════════════════════════════════════════
    # CONVERSION RÉSULTAT CP-SAT → ResultatPlanning
    # ══════════════════════════════════════════════════════════

    def _convertir_resultat(
        self,
        taches: list[Tache],
        res: "ResultatCPSAT",
        t_start: float,
    ) -> ResultatPlanning:
        """
        Traduit le résultat CP-SAT (variables résolues) en ResultatPlanning
        compatible avec le reste de l'application (Gantt, LLM...).
        """
        planifiees = []
        warnings   = []

        for t in taches:
            try:
                debut   = res.get_debut(t.id)
                fin     = res.get_fin(t.id)
                machine = res.get_machine(t.id)

                t.debut_planifie  = debut
                t.fin_planifiee   = fin
                t.machine_assignee = machine
                t.statut          = StatutTache.PLANIFIEE

                # Mettre à jour la duree réelle selon la machine choisie
                mobj = self.parc.get_machine(machine)
                lot_qte = self._get_lot_qte(t)
                t.duree_min       = int(mobj.temps_production_minutes(lot_qte))
                t.setup_min       = mobj.get_temps_setup(
                    self.parc.get_of(t.of_id).nom_produit
                )
                t.duree_totale_min = t.duree_min + t.setup_min

                planifiees.append(t)

            except Exception as e:
                t.statut = StatutTache.BLOQUEE
                warnings.append(f"Tâche non résolue : {t.id} ({e})")

        # Calcul des métriques
        fins   = [t.fin_planifiee  for t in planifiees if t.fin_planifiee]
        debuts = [t.debut_planifie for t in planifiees if t.debut_planifie]

        date_debut = min(debuts) if debuts else self.origine
        date_fin   = max(fins)   if fins   else self.origine
        makespan   = int((date_fin - date_debut).total_seconds() / 60) if fins else 0

        # Taux d'utilisation machines
        taux = {}
        for mid in self.parc.machines:
            tm = [t for t in planifiees if t.machine_assignee == mid]
            occ = sum(t.duree_totale_min for t in tm)
            taux[mid] = round((occ / makespan * 100) if makespan > 0 else 0, 1)

        # Retards
        of_en_retard  = set()
        retard_total  = 0
        for t in planifiees:
            if t.deadline and t.fin_planifiee and t.fin_planifiee > t.deadline:
                of_en_retard.add(t.of_id)
                retard_total += int(
                    (t.fin_planifiee - t.deadline).total_seconds() / 60
                )

        backend_info = (
            f"CP-SAT [{res.backend.upper()}] — "
            f"statut: {res.solver.StatusName(res.status)} — "
            f"objectif: {res.get_valeur_objectif():.0f}"
        )

        return ResultatPlanning(
            taches=taches,
            makespan_minutes=makespan,
            date_debut=date_debut,
            date_fin=date_fin,
            nb_of_en_retard=len(of_en_retard),
            taux_utilisation_machines=taux,
            retard_total_minutes=retard_total,
            temps_calcul_sec=time.perf_counter() - t_start,
            iterations=0,
            strategie_utilisee=backend_info,
            warnings=warnings,
        )

    def _get_lot_qte(self, t: Tache) -> float:
        of = self.parc.get_of(t.of_id)
        for lot in of.lots:
            if lot.id == t.lot_id:
                return lot.quantite
        return of.taille_lot

    # ══════════════════════════════════════════════════════════
    # FALLBACK HEURISTIQUE
    # ══════════════════════════════════════════════════════════

    def _fallback(self, taches: list[Tache], t_start: float) -> ResultatPlanning:
        """Bascule sur le solver heuristique (MoteurOrdonnancement)."""
        from .moteur import MoteurOrdonnancement
        moteur = MoteurOrdonnancement(
            parc=self.parc,
            horizon_heures=self.horizon_heures,
            timeout_sec=self.timeout_sec,
        )
        return moteur.planifier()
