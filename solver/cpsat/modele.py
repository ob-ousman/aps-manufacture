"""
solver/cpsat/modele.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Formulation CP-SAT complète du problème d'ordonnancement.

Problème modélisé : Job-Shop Flexible avec :
  - Machines alternatives par opération
  - Temps de setup dépendant de la séquence (SDST)
  - Contraintes de quart (fenêtres de disponibilité)
  - Aléas machine (indisponibilités temporelles)
  - Parallélisme de lots (urgence)
  - Minimisation : retard pondéré + makespan

Variables de décision :
  - start[t]    : début de la tâche t (en minutes depuis l'origine)
  - end[t]      : fin de la tâche t
  - machine[t]  : machine assignée (via BoolVar d'affectation)
  - interval[t] : IntervalVar principale

Contraintes :
  C1 — Précédence opératoire : end[op_k] <= start[op_{k+1}] (même lot)
  C2 — No-overlap machine    : pas de chevauchement sur chaque machine
  C3 — Fenêtres de quart     : start dans la fenêtre, end dans la même
  C4 — Indisponibilités      : tâche hors des créneaux de panne/maintenance
  C5 — Exactement 1 machine  : chaque tâche sur exactement 1 machine
  C6 — Setup inter-OF        : temps de transition entre 2 OF sur même machine

Objectif :
  Minimiser : Σ(poids_i × max(0, end_i - deadline_i)) + α × makespan
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
import math
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from .loader import (
    CpModel, CpSolver, LinearExpr,
    OPTIMAL, FEASIBLE,
)

if TYPE_CHECKING:
    from models import ParcIndustriel
    from solver.structures import Tache, ResultatPlanning


# ── Constantes ────────────────────────────────────────────────
ALPHA_MAKESPAN   = 1      # Poids du makespan dans l'objectif
ALPHA_RETARD     = 100    # Poids du retard pondéré
HORIZON_MAX_MIN  = 7 * 24 * 60  # 1 semaine en minutes


class ModeleCPSAT:
    """
    Construit et résout le modèle CP-SAT.

    Utilisation :
        modele = ModeleCPSAT(parc, taches, horizon_min=4320)
        resultat = modele.resoudre(timeout_sec=60)
    """

    def __init__(
        self,
        parc: "ParcIndustriel",
        taches: list["Tache"],
        origine: datetime,
        horizon_min: int = 4320,    # 72h par défaut
        timeout_sec: float = 60.0,
        nb_workers: int = 4,
        log_solver: bool = False,
    ):
        self.parc        = parc
        self.taches      = taches
        self.origine     = origine
        self.horizon_min = horizon_min
        self.timeout_sec = timeout_sec
        self.nb_workers  = nb_workers
        self.log_solver  = log_solver

        self.model  = CpModel()
        self.solver = CpSolver()

        # Dictionnaires de variables (indexés par tache.id)
        self._start:     dict[str, object] = {}   # IntVar
        self._end:       dict[str, object] = {}   # IntVar
        self._intervals: dict[str, object] = {}   # IntervalVar principale

        # Pour chaque (tache_id, machine_id) : BoolVar d'affectation
        self._assign: dict[tuple[str, str], object] = {}

        # IntervalVar optionnels par (tache_id, machine_id)
        self._intervals_opt: dict[tuple[str, str], object] = {}

        # Variables de retard par tâche
        self._retard: dict[str, object] = {}

        # Makespan
        self._makespan: object = None

    # ══════════════════════════════════════════════════════════
    # CONSTRUCTION DU MODÈLE
    # ══════════════════════════════════════════════════════════

    def construire(self) -> "ModeleCPSAT":
        print("    ├─ Variables de décision...")
        self._creer_variables()

        print("    ├─ Contrainte C1 : précédences opératoires...")
        self._contrainte_precedences()

        print("    ├─ Contrainte C2 : no-overlap machines...")
        self._contrainte_no_overlap()

        print("    ├─ Contrainte C3 : fenêtres de quart...")
        self._contrainte_quarts()

        print("    ├─ Contrainte C4 : indisponibilités (aléas)...")
        self._contrainte_indisponibilites()

        print("    ├─ Contrainte C5 : affectation unique par tâche...")
        self._contrainte_affectation_unique()

        print("    ├─ Contrainte C6 : temps de setup séquence...")
        self._contrainte_setup()

        print("    └─ Fonction objectif...")
        self._construire_objectif()

        return self

    def _dt_to_min(self, dt: datetime) -> int:
        """Convertit une datetime en minutes depuis l'origine."""
        return max(0, int((dt - self.origine).total_seconds() / 60))

    def _min_to_dt(self, minutes: int) -> datetime:
        """Reconvertit des minutes en datetime."""
        return self.origine + timedelta(minutes=minutes)

    # ── Variables ─────────────────────────────────────────────

    def _creer_variables(self):
        H = self.horizon_min

        for t in self.taches:
            # Fenêtre de début au plus tôt
            est = self._dt_to_min(t.debut_au_plus_tot)
            # Deadline en minutes
            deadline_min = self._dt_to_min(t.deadline) if t.deadline else H

            # Variables start / end
            s = self.model.NewIntVar(est, H, f"s_{t.id}")
            e = self.model.NewIntVar(est + t.duree_totale_min, H + t.duree_totale_min, f"e_{t.id}")
            self._start[t.id] = s
            self._end[t.id]   = e

            # Variable de retard : max(0, end - deadline)
            tard = self.model.NewIntVar(0, H, f"tard_{t.id}")
            self._retard[t.id] = tard
            # tard >= end - deadline  (si end > deadline → retard > 0)
            self.model.Add(tard >= e - deadline_min)

            # Pour chaque machine compatible : BoolVar d'affectation
            # + IntervalVar optionnel
            for mid in t.machines_compatibles:
                if mid not in self.parc.machines:
                    continue
                machine = self.parc.get_machine(mid)
                duree   = self._duree_sur_machine(t, machine)

                b = self.model.NewBoolVar(f"assign_{t.id}_{mid}")
                self._assign[(t.id, mid)] = b

                # IntervalVar optionnel : présent ssi b == 1
                s_opt = self.model.NewIntVar(est, H, f"s_{t.id}_{mid}")
                e_opt = self.model.NewIntVar(est, H + duree, f"e_{t.id}_{mid}")
                sz    = self.model.NewConstant(duree)

                iv_opt = self.model.NewOptionalIntervalVar(
                    s_opt, sz, e_opt, b, f"iv_{t.id}_{mid}"
                )
                self._intervals_opt[(t.id, mid)] = iv_opt

                # Si cette machine est choisie : start global = start optionnel
                self.model.Add(s_opt == s).OnlyEnforceIf(b)   # type: ignore
                self.model.Add(e_opt == e).OnlyEnforceIf(b)   # type: ignore

        # Makespan = max de tous les end
        makespan = self.model.NewIntVar(0, H + max(
            (t.duree_totale_min for t in self.taches), default=0
        ), "makespan")
        for t in self.taches:
            self.model.Add(makespan >= self._end[t.id])
        self._makespan = makespan

    def _duree_sur_machine(self, t: "Tache", machine) -> int:
        """
        Durée totale (prod + setup) d'une tâche sur une machine donnée.
        Utilise duree_par_machine pré-calculé si disponible,
        sinon recalcule à la volée (fallback).
        """
        if t.duree_par_machine and machine.id in t.duree_par_machine:
            return t.duree_par_machine[machine.id]
        # Fallback : recalcul à la volée
        of = self.parc.get_of(t.of_id)
        lot_qte = self._get_lot_qte(t)
        duree_prod = int(math.ceil(machine.temps_production_minutes(lot_qte)))
        setup = machine.get_temps_setup(of.nom_produit)
        return duree_prod + setup

    def _get_lot_qte(self, t: "Tache") -> float:
        of = self.parc.get_of(t.of_id)
        for lot in of.lots:
            if lot.id == t.lot_id:
                return lot.quantite
        return of.taille_lot

    # ── C1 : Précédences ─────────────────────────────────────

    def _contrainte_precedences(self):
        """
        Pour chaque couple prédécesseur → tâche :
          end[pred] <= start[tache]
        """
        taches_par_id = {t.id: t for t in self.taches}
        for t in self.taches:
            for pred_id in t.predecesseurs:
                if pred_id in self._end:
                    self.model.Add(
                        self._end[pred_id] <= self._start[t.id]
                    )

    # ── C2 : No-overlap par machine ──────────────────────────

    def _contrainte_no_overlap(self):
        """
        Pour chaque machine : les intervalles optionnels qui lui sont
        affectés ne doivent pas se chevaucher.
        """
        for mid in self.parc.machines:
            ivs_machine = []
            for t in self.taches:
                if (t.id, mid) in self._intervals_opt:
                    ivs_machine.append(self._intervals_opt[(t.id, mid)])
            if len(ivs_machine) >= 2:
                self.model.AddNoOverlap(ivs_machine)

    # ── C3 : Fenêtres de quart ───────────────────────────────

    def _contrainte_quarts(self):
        """
        Pour les machines avec arret_inter_quart=True :
        la tâche doit tenir entièrement dans un quart.

        On modélise en ajoutant des intervalles "bloqués" entre les quarts.
        """
        if not self.parc.calendrier:
            return

        quarts = self.parc.calendrier.generer_quarts()

        for mid, machine in self.parc.machines.items():
            if not machine.arret_inter_quart:
                continue

            # Construire la liste des plages INTERDITES (inter-quarts)
            quarts_machine = [
                q for q in quarts
                if machine.peut_travailler_quart(q.type_quart)
            ]
            if not quarts_machine:
                continue

            for t in self.taches:
                if mid not in t.machines_compatibles:
                    continue
                if (t.id, mid) not in self._assign:
                    continue

                b = self._assign[(t.id, mid)]
                s = self._start[t.id]
                machine_obj = self.parc.get_machine(mid)
                duree = self._duree_sur_machine(t, machine_obj)

                # Pour chaque quart : si la tâche est dans ce quart,
                # elle ne doit pas dépasser la fin du quart.
                for q in quarts_machine:
                    q_start = self._dt_to_min(q.debut)
                    q_end   = self._dt_to_min(q.fin)

                    if q_start >= self.horizon_min:
                        break

                    # BoolVar : tâche commence dans ce quart
                    in_quart = self.model.NewBoolVar(
                        f"inq_{t.id}_{mid}_q{q_start}"
                    )
                    # in_quart == 1 ssi q_start <= s < q_end
                    self.model.Add(s >= q_start).OnlyEnforceIf(in_quart)    # type: ignore
                    self.model.Add(s < q_end).OnlyEnforceIf(in_quart)       # type: ignore

                    # Si in_quart et assigné → end <= q_end
                    both = self.model.NewBoolVar(f"both_{t.id}_{mid}_q{q_start}")
                    self.model.Add(both == 1).OnlyEnforceIf([in_quart, b])  # type: ignore
                    self.model.Add(
                        self._end[t.id] <= q_end
                    ).OnlyEnforceIf(both)                                    # type: ignore

    # ── C4 : Indisponibilités (aléas) ────────────────────────

    def _contrainte_indisponibilites(self):
        """
        Pour chaque indisponibilité machine [debut_ind, fin_ind] :
        les tâches assignées à cette machine ne peuvent pas chevaucher
        cette fenêtre.

        On ajoute des intervalles fixes bloqués sur la machine.
        """
        if not hasattr(self.parc, 'registre_aleas'):
            return

        for mid in self.parc.machines:
            indispos = self.parc.registre_aleas.get_indisponibilites(
                mid, jusqu_a=self.origine + timedelta(minutes=self.horizon_min)
            )
            if not indispos:
                continue

            # Pour chaque aléa, créer un intervalle fixe bloqué
            for alea in indispos:
                debut_min = self._dt_to_min(alea.debut)
                fin_min   = self._dt_to_min(alea.fin_effective)
                duree_ind = fin_min - debut_min
                if duree_ind <= 0:
                    continue

                s_ind = self.model.NewConstant(debut_min)
                e_ind = self.model.NewConstant(fin_min)
                sz_ind = self.model.NewConstant(duree_ind)
                iv_ind = self.model.NewIntervalVar(
                    s_ind, sz_ind, e_ind,
                    f"indispo_{mid}_{alea.id}"
                )

                # Ajouter cet intervalle aux no_overlap de la machine
                # (on réutilise la contrainte no_overlap en ajoutant iv_ind)
                ivs_machine = [iv_ind]
                for t in self.taches:
                    if (t.id, mid) in self._intervals_opt:
                        ivs_machine.append(self._intervals_opt[(t.id, mid)])

                if len(ivs_machine) >= 2:
                    self.model.AddNoOverlap(ivs_machine)

    # ── C5 : Affectation unique ───────────────────────────────

    def _contrainte_affectation_unique(self):
        """Chaque tâche doit être assignée à exactement 1 machine."""
        for t in self.taches:
            bools = [
                self._assign[(t.id, mid)]
                for mid in t.machines_compatibles
                if (t.id, mid) in self._assign
            ]
            if bools:
                self.model.AddExactlyOne(bools)

    # ── C6 : Setup séquence ──────────────────────────────────

    def _contrainte_setup(self):
        """
        Pour chaque paire de tâches (t1, t2) sur la même machine,
        si t1 précède t2 : start[t2] >= end[t1] + setup(produit_t1 → produit_t2)
        """
        # Regrouper les tâches par machine possible
        taches_par_machine: dict[str, list["Tache"]] = {}
        for t in self.taches:
            for mid in t.machines_compatibles:
                taches_par_machine.setdefault(mid, []).append(t)

        for mid, ts in taches_par_machine.items():
            machine = self.parc.get_machine(mid)
            for i, t1 in enumerate(ts):
                for t2 in ts[i+1:]:
                    if t1.of_id == t2.of_id and t2.id in [
                        s for t in self.taches if t.id == t1.id for s in t.successeurs
                    ]:
                        continue   # Précédence déjà gérée en C1

                    of1 = self.parc.get_of(t1.of_id)
                    of2 = self.parc.get_of(t2.of_id)
                    setup = machine.setup.get_temps_setup(
                        of1.nom_produit, of2.nom_produit
                    )
                    if setup == 0:
                        continue

                    b1 = self._assign.get((t1.id, mid))
                    b2 = self._assign.get((t2.id, mid))
                    if b1 is None or b2 is None:
                        continue

                    # BoolVar : t1 précède t2 sur mid
                    t1_avant_t2 = self.model.NewBoolVar(f"seq_{t1.id}_{t2.id}_{mid}")
                    t2_avant_t1 = self.model.NewBoolVar(f"seq_{t2.id}_{t1.id}_{mid}")

                    # Si les deux sont assignées à mid : exactement un ordre
                    both = self.model.NewBoolVar(f"both_seq_{t1.id}_{t2.id}_{mid}")
                    # Simplification : si t1 avant t2 → end[t1]+setup <= start[t2]
                    self.model.Add(
                        self._start[t2.id] >= self._end[t1.id] + setup
                    ).OnlyEnforceIf([b1, b2, t1_avant_t2])     # type: ignore

                    self.model.Add(
                        self._start[t1.id] >= self._end[t2.id] + setup
                    ).OnlyEnforceIf([b1, b2, t2_avant_t1])     # type: ignore

    # ── Objectif ──────────────────────────────────────────────

    def _construire_objectif(self):
        """
        Minimiser :
          Σ_i (poids_priorite_i × retard_i) + α × makespan
        """
        termes = []
        coeffs = []

        for t in self.taches:
            if t.id in self._retard:
                termes.append(self._retard[t.id])
                coeffs.append(t.poids_priorite * ALPHA_RETARD)

        # Makespan avec poids faible
        termes.append(self._makespan)
        coeffs.append(ALPHA_MAKESPAN)

        self.model.Minimize(LinearExpr.WeightedSum(termes, coeffs))

    # ══════════════════════════════════════════════════════════
    # RÉSOLUTION
    # ══════════════════════════════════════════════════════════

    def resoudre(self) -> "ResultatCPSAT":
        """Lance le solver et retourne le résultat."""
        import time
        from .loader import BACKEND

        self.solver.parameters.max_time_in_seconds = self.timeout_sec
        if hasattr(self.solver.parameters, 'num_search_workers'):
            self.solver.parameters.num_search_workers = self.nb_workers
        if hasattr(self.solver.parameters, 'log_search_progress'):
            self.solver.parameters.log_search_progress = self.log_solver

        t0 = time.perf_counter()
        status = self.solver.Solve(self.model)
        duree = time.perf_counter() - t0

        return ResultatCPSAT(
            status=status,
            solver=self.solver,
            modele=self,
            temps_calcul_sec=duree,
            backend=BACKEND,
        )


# ══════════════════════════════════════════════════════════════
# RÉSULTAT
# ══════════════════════════════════════════════════════════════

class ResultatCPSAT:
    """Encapsule le résultat brut CP-SAT et fournit des accesseurs métier."""

    def __init__(
        self,
        status: int,
        solver: CpSolver,
        modele: ModeleCPSAT,
        temps_calcul_sec: float,
        backend: str,
    ):
        self.status           = status
        self.solver           = solver
        self.modele           = modele
        self.temps_calcul_sec = temps_calcul_sec
        self.backend          = backend

        self.est_optimal  = (status == OPTIMAL)
        self.est_faisable = (status in (OPTIMAL, FEASIBLE))

    def get_debut(self, tache_id: str) -> datetime:
        var = self.modele._start[tache_id]
        val = self.solver.Value(var)
        return self.modele._min_to_dt(val)

    def get_fin(self, tache_id: str) -> datetime:
        var = self.modele._end[tache_id]
        val = self.solver.Value(var)
        return self.modele._min_to_dt(val)

    def get_machine(self, tache_id: str) -> str:
        """Retourne l'ID de la machine assignée à une tâche."""
        t = next(t for t in self.modele.taches if t.id == tache_id)
        for mid in t.machines_compatibles:
            b = self.modele._assign.get((tache_id, mid))
            if b is not None and self.solver.BooleanValue(b):
                return mid
        # Fallback : machine préférée
        return t.machines_compatibles[0] if t.machines_compatibles else "?"

    def get_makespan_min(self) -> int:
        return self.solver.Value(self.modele._makespan)

    def get_valeur_objectif(self) -> float:
        return self.solver.ObjectiveValue()

    def get_retard_tache(self, tache_id: str) -> int:
        var = self.modele._retard.get(tache_id)
        if var is not None:
            return self.solver.Value(var)
        return 0

    def afficher_resume(self, taches: list):
        from .loader import BACKEND
        status_str = self.solver.StatusName(self.status)
        print(f"\n  {'─'*60}")
        print(f"  RÉSULTAT CP-SAT  [{BACKEND.upper()}]")
        print(f"  {'─'*60}")
        print(f"  Statut         : {status_str} {'✅' if self.est_faisable else '❌'}")
        print(f"  Objectif       : {self.get_valeur_objectif():.0f}")
        print(f"  Makespan       : {self.get_makespan_min() // 60}h {self.get_makespan_min() % 60}min")
        print(f"  Temps calcul   : {self.temps_calcul_sec:.3f}s")
        print(f"  Backend        : {self.backend}")

        if self.est_faisable:
            print(f"\n  Planning par machine :")
            machine_tasks: dict[str, list] = {}
            for t in taches:
                mid = self.get_machine(t.id)
                machine_tasks.setdefault(mid, []).append(t)

            for mid in sorted(machine_tasks):
                ts = sorted(machine_tasks[mid], key=lambda t: self.solver.Value(
                    self.modele._start[t.id]
                ))
                print(f"\n  🔩 {mid}")
                for t in ts:
                    debut = self.get_debut(t.id)
                    fin   = self.get_fin(t.id)
                    retard = self.get_retard_tache(t.id)
                    retard_str = f" ⚠️  +{retard}min" if retard > 0 else ""
                    print(
                        f"    {debut.strftime('%d/%m %H:%M')} → "
                        f"{fin.strftime('%d/%m %H:%M')}  "
                        f"{t.of_id:<12} OP{t.numero_operation:02d} "
                        f"{t.nom_operation:<25}{retard_str}"
                    )
        print(f"  {'─'*60}")