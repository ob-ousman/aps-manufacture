"""
solver/moteur.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Moteur d'ordonnancement par contraintes.

Algorithme : Priority-Dispatching + Local Search
─────────────────────────────────────────────────
Phase 1 — Construction (Priority Dispatching)
  • Trier les tâches par priorité décroissante
  • Pour chaque tâche, trouver le créneau le plus tôt possible
    sur la machine la plus rapide disponible
  • Respecter : séquence opérations, quarts, setup, pannes

Phase 2 — Amélioration (Local Search / Swap)
  • Tenter des permutations de tâches sur chaque machine
  • Accepter si le makespan ou le retard pondéré diminue

Compatible OR-Tools CP-SAT en remplacement ultérieur :
  le ConstructeurTaches et les contraintes restent identiques.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
import time
import copy
from datetime import datetime, timedelta
from typing import Optional

from .structures import Tache, StatutTache, ResultatPlanning
from .contraintes import VérificateurContraintes
from .constructeur_taches import ConstructeurTaches


class MoteurOrdonnancement:
    """
    Ordonnanceur principal.

    Usage :
        moteur = MoteurOrdonnancement(parc, horizon_heures=72)
        resultat = moteur.planifier()
    """

    def __init__(
        self,
        parc,                            # ParcIndustriel
        horizon_heures: int = 72,        # Fenêtre de planification
        timeout_sec: float = 30.0,       # Limite de temps calcul
        nb_iterations_ls: int = 200,     # Itérations local search
        penalite_retard: int = 10,       # Facteur poids retard vs makespan
    ):
        self.parc = parc
        self.horizon_heures = horizon_heures
        self.timeout_sec = timeout_sec
        self.nb_iterations_ls = nb_iterations_ls
        self.penalite_retard = penalite_retard

        self.origine = datetime.now()
        self.horizon = self.origine + timedelta(hours=horizon_heures)

        self._verificateur = VérificateurContraintes(parc.calendrier)
        self._constructeur = ConstructeurTaches(parc)

        # État interne du solver
        # {machine_id: [(debut, fin, tache_id), ...]}
        self._planning: dict[str, list[tuple[datetime, datetime, str]]] = {}
        # {tache_id: datetime_fin}
        self._fin_par_tache: dict[str, datetime] = {}

    # ══════════════════════════════════════════════════════════════
    # POINT D'ENTRÉE PRINCIPAL
    # ══════════════════════════════════════════════════════════════

    def planifier(self, of_ids: list[str] | None = None) -> ResultatPlanning:
        """
        Lance l'ordonnancement complet.
        Retourne un ResultatPlanning avec toutes les tâches affectées.
        """
        t_start = time.perf_counter()
        print("\n  🔧 Construction des tâches...")

        taches = self._constructeur.construire(of_ids)
        self._constructeur.resume(taches)

        # Initialiser le planning vide
        self._planning = {mid: [] for mid in self.parc.machines}
        self._fin_par_tache = {}

        print("\n  ⚙️  Phase 1 : Priority Dispatching...")
        taches = self._phase_dispatching(taches)

        print(f"  ⚙️  Phase 2 : Local Search ({self.nb_iterations_ls} iters)...")
        taches = self._phase_local_search(taches)

        t_end = time.perf_counter()

        resultat = self._construire_resultat(
            taches=taches,
            temps_calcul=t_end - t_start,
        )
        resultat.afficher_resume()
        return resultat

    # ══════════════════════════════════════════════════════════════
    # PHASE 1 — PRIORITY DISPATCHING
    # ══════════════════════════════════════════════════════════════

    def _phase_dispatching(self, taches: list[Tache]) -> list[Tache]:
        """
        Algorithme glouton :
        À chaque étape, prendre la tâche prête la plus prioritaire
        et l'affecter au créneau le plus tôt sur la meilleure machine.
        """
        taches_restantes = list(taches)
        taches_terminees_ids: set[str] = set()
        iterations = 0
        max_iter = len(taches) * 3  # Garde-fou boucle infinie

        while taches_restantes and iterations < max_iter:
            iterations += 1

            # Sélectionner les tâches prêtes (prédécesseurs OK)
            pretes = [
                t for t in taches_restantes
                if t.est_prete(taches_terminees_ids)
            ]

            if not pretes:
                # Tâches bloquées (dépendance circulaire ou deadline passée)
                for t in taches_restantes:
                    t.statut = StatutTache.BLOQUEE
                break

            # Trier par priorité décroissante, puis par deadline ascendante (EDD)
            pretes.sort(key=lambda t: (
                -t.poids_priorite,
                t.deadline or datetime.max,
                t.debut_au_plus_tot,
            ))

            # Prendre la tâche la plus prioritaire
            tache = pretes[0]

            # Trouver le meilleur créneau
            affecte = self._affecter_tache(tache)

            if affecte:
                taches_restantes.remove(tache)
                taches_terminees_ids.add(tache.id)
            else:
                # Pas de créneau trouvé dans l'horizon → marquer bloquée
                tache.statut = StatutTache.BLOQUEE
                taches_restantes.remove(tache)

        return taches

    def _affecter_tache(self, tache: Tache) -> bool:
        """
        Cherche le créneau le plus tôt sur la meilleure machine.
        Retourne True si une affectation a été trouvée.
        """
        meilleur_debut: Optional[datetime] = None
        meilleure_machine_id: Optional[str] = None
        meilleur_score = float('inf')

        for machine_id in tache.machines_compatibles:
            if machine_id not in self.parc.machines:
                continue
            machine = self.parc.get_machine(machine_id)

            # Calculer la durée réelle sur cette machine (vitesse spécifique)
            duree_prod = machine.temps_production_minutes(
                # Retrouver la quantité du lot depuis le parc
                self._get_quantite_lot(tache)
            )
            setup = machine.get_temps_setup(
                self.parc.get_of(tache.of_id).nom_produit
            )
            duree_totale = int(duree_prod) + setup

            debut = self._trouver_premier_creneau(
                machine=machine,
                duree_min=duree_totale,
                pas_avant=self._calculer_pas_avant(tache),
            )

            if debut is None:
                continue

            fin = debut + timedelta(minutes=duree_totale)

            # Valider toutes les contraintes
            planning_existant = {
                mid: [(d, f) for d, f, _ in creneaux]
                for mid, creneaux in self._planning.items()
            }
            valide, msgs = self._verificateur.valider_affectation(
                tache=tache,
                machine=machine,
                debut=debut,
                fin=fin,
                planning_existant=planning_existant,
                fin_par_tache=self._fin_par_tache,
            )

            if not valide:
                continue

            # Score : minimiser (début + retard pondéré)
            score = (debut - self.origine).total_seconds() / 60
            if tache.deadline and fin > tache.deadline:
                retard_min = (fin - tache.deadline).total_seconds() / 60
                score += retard_min * self.penalite_retard

            # Bonus machine préférée (première de la liste)
            if machine_id == tache.machines_compatibles[0]:
                score -= 1

            if score < meilleur_score:
                meilleur_score = score
                meilleur_debut = debut
                meilleure_machine_id = machine_id
                # Mettre à jour la durée de la tâche avec la machine réelle
                tache.duree_min = int(duree_prod)
                tache.setup_min = setup
                tache.duree_totale_min = duree_totale

        if meilleur_debut is None or meilleure_machine_id is None:
            return False

        # Affecter
        machine = self.parc.get_machine(meilleure_machine_id)
        fin = meilleur_debut + timedelta(minutes=tache.duree_totale_min)

        tache.machine_assignee = meilleure_machine_id
        tache.debut_planifie = meilleur_debut
        tache.fin_planifiee = fin
        tache.statut = StatutTache.PLANIFIEE
        tache.peut_chevaucher_quart = not machine.arret_inter_quart

        # Enregistrer dans le planning
        self._planning[meilleure_machine_id].append(
            (meilleur_debut, fin, tache.id)
        )
        self._fin_par_tache[tache.id] = fin

        # Mettre à jour le dernier produit fabriqué sur la machine
        machine.dernier_produit_fabrique = self.parc.get_of(tache.of_id).nom_produit

        return True

    def _trouver_premier_creneau(
        self,
        machine,
        duree_min: int,
        pas_avant: datetime,
    ) -> Optional[datetime]:
        """
        Retourne le premier instant possible pour démarrer une tâche
        de `duree_min` minutes sur `machine`, pas avant `pas_avant`.
        Prend en compte :
          - les tâches déjà planifiées sur la machine
          - les aléas (pannes, maintenances) du registre
          - les quarts de travail si arret_inter_quart=True
        """
        # Fusionner les occupations : tâches planifiées + aléas
        creneaux_occupes = sorted(
            self._planning.get(machine.id, []),
            key=lambda x: x[0]
        )

        # Ajouter les indisponibilités du registre d'aléas
        indispos_aléas = []
        if hasattr(self.parc, 'registre_aleas'):
            for alea in self.parc.registre_aleas.get_indisponibilites(
                machine.id, depuis=self.origine, jusqu_a=self.horizon
            ):
                indispos_aléas.append(
                    (alea.debut, alea.fin_effective, f"ALEA:{alea.type_alea.value}")
                )

        # Fusionner et trier toutes les indisponibilités
        toutes_occupations = sorted(
            creneaux_occupes + indispos_aléas,
            key=lambda x: x[0]
        )

        candidat = max(pas_avant, self.origine)

        # Chercher le premier trou libre suffisamment long
        MAX_ITER = 200
        for _ in range(MAX_ITER):
            # Vérifier si le candidat tombe dans une indisponibilité
            bloque = False
            for (debut_occ, fin_occ, _) in toutes_occupations:
                if debut_occ <= candidat < fin_occ:
                    # On est dans une occupation : sauter à la fin
                    candidat = fin_occ
                    bloque = True
                    break
                if candidat + timedelta(minutes=duree_min) > debut_occ and candidat < debut_occ:
                    # La tâche déborderait dans une occupation : sauter après
                    candidat = fin_occ
                    bloque = True
                    break

            if bloque:
                continue

            # Candidat libre — ajuster pour les quarts si nécessaire
            if machine.arret_inter_quart and self.parc.calendrier:
                candidat_ajuste = self._ajuster_pour_quart(
                    machine=machine,
                    debut_candidat=candidat,
                    duree_min=duree_min,
                )
                if candidat_ajuste != candidat:
                    candidat = candidat_ajuste
                    continue  # Revérifier après ajustement quart

            # Créneau valide trouvé
            break

        if candidat > self.horizon:
            return None

        return candidat

    def _ajuster_pour_quart(
        self,
        machine,
        debut_candidat: datetime,
        duree_min: int,
    ) -> datetime:
        """
        Ajuste le début pour que la tâche tienne entièrement dans un quart.
        Si la tâche déborde du quart courant, la déplace au début du quart suivant.
        """
        MAX_ITER = 20
        for _ in range(MAX_ITER):
            quart = self.parc.calendrier.quart_pour_datetime(debut_candidat)

            if quart is None:
                # Hors quart : aller au prochain début de quart
                try:
                    debut_candidat = self.parc.calendrier.prochain_debut_quart(
                        debut_candidat
                    )
                except ValueError:
                    break
                continue

            # Vérifier que la machine est autorisée sur ce quart
            if not machine.peut_travailler_quart(quart.type_quart):
                debut_candidat = self.parc.calendrier.prochain_debut_quart(
                    quart.fin
                )
                continue

            fin_prevue = debut_candidat + timedelta(minutes=duree_min)

            if fin_prevue <= quart.fin:
                # Tient dans le quart ✓
                return debut_candidat

            # Déborde → repousser au début du quart suivant
            try:
                debut_candidat = self.parc.calendrier.prochain_debut_quart(
                    quart.fin - timedelta(minutes=1)
                )
            except ValueError:
                break

        return debut_candidat

    # ══════════════════════════════════════════════════════════════
    # PHASE 2 — LOCAL SEARCH (amélioration)
    # ══════════════════════════════════════════════════════════════

    def _phase_local_search(self, taches: list[Tache]) -> list[Tache]:
        """
        Tentatives d'amélioration par échange de tâches sur la même machine.
        Objectif : réduire le makespan pondéré et les retards.
        """
        score_initial = self._calculer_score(taches)
        meilleur_score = score_initial
        meilleures_taches = copy.deepcopy(taches)

        t_start = time.perf_counter()

        for i in range(self.nb_iterations_ls):
            if time.perf_counter() - t_start > self.timeout_sec * 0.5:
                break  # Garder la moitié du budget pour d'autres usages

            # Choisir une machine au hasard avec au moins 2 tâches planifiées
            import random
            machines_avec_taches = [
                mid for mid, creneaux in self._planning.items()
                if len(creneaux) >= 2
            ]
            if not machines_avec_taches:
                break

            machine_id = random.choice(machines_avec_taches)

            # Tâches planifiées sur cette machine
            taches_machine = [
                t for t in taches
                if t.machine_assignee == machine_id
                and t.statut == StatutTache.PLANIFIEE
            ]
            if len(taches_machine) < 2:
                continue

            # Tenter un échange de deux tâches adjacentes
            idx = random.randint(0, len(taches_machine) - 2)
            t1 = taches_machine[idx]
            t2 = taches_machine[idx + 1]

            # Ne pas échanger si dépendance entre elles
            if t2.id in t1.successeurs or t1.id in t2.predecesseurs:
                continue

            # Sauvegarder l'état
            saved_t1 = (t1.debut_planifie, t1.fin_planifiee, t1.setup_min)
            saved_t2 = (t2.debut_planifie, t2.fin_planifiee, t2.setup_min)

            # Essayer d'inverser l'ordre
            if self._tenter_echange(t1, t2, taches):
                nouveau_score = self._calculer_score(taches)
                if nouveau_score < meilleur_score:
                    meilleur_score = nouveau_score
                    meilleures_taches = copy.deepcopy(taches)
                else:
                    # Annuler l'échange
                    t1.debut_planifie, t1.fin_planifiee, t1.setup_min = saved_t1
                    t2.debut_planifie, t2.fin_planifiee, t2.setup_min = saved_t2

        amelioration = score_initial - meilleur_score
        print(f"     Score initial : {score_initial:.0f} → "
              f"final : {meilleur_score:.0f} "
              f"(amélioration : {amelioration:.0f})")

        return meilleures_taches

    def _tenter_echange(
        self, t1: Tache, t2: Tache, taches: list[Tache]
    ) -> bool:
        """
        Tente d'inverser t1 et t2 sur leur machine commune.
        Retourne True si l'échange est valide et effectué.
        """
        if not t1.debut_planifie or not t2.debut_planifie:
            return False

        machine = self.parc.get_machine(t1.machine_assignee)

        # t2 passe en premier, puis t1
        nouveau_debut_t2 = min(t1.debut_planifie, t2.debut_planifie)
        nouveau_debut_t2 = max(nouveau_debut_t2, t2.debut_au_plus_tot)

        # Recalcul setup pour le nouvel ordre
        of_t2 = self.parc.get_of(t2.of_id)
        of_t1 = self.parc.get_of(t1.of_id)
        setup_t2 = machine.setup.get_temps_setup(None, of_t2.nom_produit)
        nouveau_debut_t1 = (
            nouveau_debut_t2
            + timedelta(minutes=t2.duree_min + setup_t2)
        )
        setup_t1 = machine.setup.get_temps_setup(
            of_t2.nom_produit, of_t1.nom_produit
        )

        fin_t2 = nouveau_debut_t2 + timedelta(minutes=t2.duree_min + setup_t2)
        fin_t1 = nouveau_debut_t1 + timedelta(minutes=t1.duree_min + setup_t1)

        # Vérifier les contraintes de quart
        if machine.arret_inter_quart and self.parc.calendrier:
            ok2, _ = self._verificateur.respecte_quart(machine, nouveau_debut_t2, fin_t2)
            ok1, _ = self._verificateur.respecte_quart(machine, nouveau_debut_t1, fin_t1)
            if not ok2 or not ok1:
                return False

        # Appliquer
        t2.debut_planifie = nouveau_debut_t2
        t2.fin_planifiee = fin_t2
        t2.setup_min = setup_t2
        t1.debut_planifie = nouveau_debut_t1
        t1.fin_planifiee = fin_t1
        t1.setup_min = setup_t1

        return True

    # ══════════════════════════════════════════════════════════════
    # UTILITAIRES
    # ══════════════════════════════════════════════════════════════

    def _calculer_pas_avant(self, tache: Tache) -> datetime:
        """
        Calcule le premier instant possible pour une tâche,
        en tenant compte de ses prédécesseurs.
        """
        pas_avant = tache.debut_au_plus_tot

        for pred_id in tache.predecesseurs:
            if pred_id in self._fin_par_tache:
                fin_pred = self._fin_par_tache[pred_id]
                if fin_pred > pas_avant:
                    pas_avant = fin_pred

        return pas_avant

    def _get_quantite_lot(self, tache: Tache) -> float:
        """Retrouve la quantité du lot associé à la tâche."""
        of = self.parc.get_of(tache.of_id)
        for lot in of.lots:
            if lot.id == tache.lot_id:
                return lot.quantite
        return of.taille_lot  # Fallback

    def _calculer_score(self, taches: list[Tache]) -> float:
        """
        Fonction objectif : minimiser makespan + retard pondéré.
        Score plus bas = meilleur planning.
        """
        score = 0.0

        fins = [
            t.fin_planifiee for t in taches
            if t.fin_planifiee and t.statut == StatutTache.PLANIFIEE
        ]
        if fins:
            makespan = (max(fins) - self.origine).total_seconds() / 60
            score += makespan

        for t in taches:
            if t.fin_planifiee and t.deadline and t.fin_planifiee > t.deadline:
                retard = (t.fin_planifiee - t.deadline).total_seconds() / 60
                score += retard * self.penalite_retard * t.poids_priorite / 100

        return score

    def _construire_resultat(
        self, taches: list[Tache], temps_calcul: float
    ) -> ResultatPlanning:
        """Construit le ResultatPlanning final."""
        planifiees = [t for t in taches if t.statut == StatutTache.PLANIFIEE]
        bloquees   = [t for t in taches if t.statut == StatutTache.BLOQUEE]

        fins = [t.fin_planifiee for t in planifiees if t.fin_planifiee]
        debuts = [t.debut_planifie for t in planifiees if t.debut_planifie]

        date_debut = min(debuts) if debuts else self.origine
        date_fin   = max(fins)   if fins   else self.origine
        makespan   = int((date_fin - date_debut).total_seconds() / 60) if fins else 0

        # Taux d'utilisation par machine
        taux = {}
        for mid in self.parc.machines:
            taches_m = [t for t in planifiees if t.machine_assignee == mid]
            temps_occupe = sum(t.duree_totale_min for t in taches_m)
            taux[mid] = round((temps_occupe / makespan * 100) if makespan > 0 else 0, 1)

        # Retards
        of_en_retard = set()
        retard_total = 0
        for t in planifiees:
            if t.deadline and t.fin_planifiee and t.fin_planifiee > t.deadline:
                of_en_retard.add(t.of_id)
                retard_total += int((t.fin_planifiee - t.deadline).total_seconds() / 60)

        warnings = []
        for t in bloquees:
            warnings.append(f"Tâche non planifiée : {t.id} (vérifier machines/quarts)")

        return ResultatPlanning(
            taches=taches,
            makespan_minutes=makespan,
            date_debut=date_debut,
            date_fin=date_fin,
            nb_of_en_retard=len(of_en_retard),
            taux_utilisation_machines=taux,
            retard_total_minutes=retard_total,
            temps_calcul_sec=temps_calcul,
            iterations=self.nb_iterations_ls,
            strategie_utilisee="Priority Dispatching + Local Search",
            warnings=warnings,
        )
