"""
demo_solver.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Test d'intégration complet :
  1. Création du parc (machines, gammes, OF)
  2. Ordonnancement initial
  3. Affichage Gantt
  4. Simulation d'une panne → recalcul du planning
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from datetime import datetime, timedelta, date
from models import (
    Machine, SetupConfig,
    GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, NiveauUrgence,
    CalendrierProduction, TypeQuart,
    ParcIndustriel,
)
from solver import MoteurOrdonnancement, afficher_gantt, afficher_planning_detaille


def construire_parc() -> ParcIndustriel:
    """Construit un parc de démonstration complet."""
    parc = ParcIndustriel(nom="Atelier Mécanique Précision")

    # ── Machines ──────────────────────────────────────────────────
    setup_fraise = SetupConfig(
        temps_defaut_min=30,
        matrice_changement={
            "PIECE_A": {"PIECE_B": 20, "PIECE_C": 40},
            "PIECE_B": {"PIECE_A": 20, "PIECE_C": 25},
            "PIECE_C": {"PIECE_A": 40, "PIECE_B": 25},
        }
    )

    parc.ajouter_machine(Machine(
        id="FR-01", nom="Fraiseuse CNC #1", type_machine="fraiseuse_cnc",
        vitesse_production=12.0, arret_inter_quart=True,
        quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM],
        setup=setup_fraise,
    ))
    parc.ajouter_machine(Machine(
        id="FR-02", nom="Fraiseuse CNC #2", type_machine="fraiseuse_cnc",
        vitesse_production=10.0, arret_inter_quart=True,
        quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT],
        setup=setup_fraise,
    ))
    parc.ajouter_machine(Machine(
        id="TO-01", nom="Tour CN", type_machine="tour_cn",
        vitesse_production=18.0, arret_inter_quart=False,
        quarts_autorises=list(TypeQuart),
        setup=SetupConfig(temps_defaut_min=15),
    ))
    parc.ajouter_machine(Machine(
        id="CT-01", nom="Table Contrôle", type_machine="controle",
        vitesse_production=30.0, arret_inter_quart=True,
        quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM],
        setup=SetupConfig(temps_defaut_min=5),
    ))

    # ── Gammes ────────────────────────────────────────────────────
    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-A", nom_produit="PIECE_A", version="v2",
        operations=[
            Operation(10, "Fraisage ébauche", TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Tournage finition", TypeOperation.USINAGE,
                      ["TO-01"]),
            Operation(30, "Contrôle dimensionnel", TypeOperation.CONTROLE,
                      ["CT-01"]),
        ]
    ))
    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-B", nom_produit="PIECE_B", version="v1",
        operations=[
            Operation(10, "Fraisage complet", TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Contrôle visuel", TypeOperation.CONTROLE,
                      ["CT-01"]),
        ]
    ))

    # ── Calendrier ────────────────────────────────────────────────
    parc.calendrier = CalendrierProduction(
        date_debut=datetime.now().date(),
        date_fin=(datetime.now() + timedelta(days=4)).date(),
        quarts_actifs=list(TypeQuart),
    )

    return parc


def creer_ofs(parc: ParcIndustriel):
    """Crée et injecte les OF dans le parc."""
    maintenant = datetime.now()

    # OF#1 — Normal, 240 pièces A, livraison dans 3 jours
    parc.ajouter_of(OrdreFabrication(
        id="OF-001", nom_produit="PIECE_A", gamme_id="GAM-A",
        quantite_cible=120, taille_lot=60,
        urgence=NiveauUrgence.NORMAL,
        date_lancement_souhaitee=maintenant + timedelta(hours=1),
        date_fin_souhaitee=maintenant + timedelta(hours=48),
        client="Renault SAS",
    ))

    # OF#2 — Urgent, 80 pièces B, livraison dans 20h
    parc.ajouter_of(OrdreFabrication(
        id="OF-002", nom_produit="PIECE_B", gamme_id="GAM-B",
        quantite_cible=80, taille_lot=40,
        urgence=NiveauUrgence.URGENT,
        date_lancement_souhaitee=maintenant,
        date_fin_souhaitee=maintenant + timedelta(hours=20),
        client="Airbus",
        parallelisme_force=True,
    ))

    # OF#3 — Critique, 50 pièces A, livraison dans 10h
    parc.ajouter_of(OrdreFabrication(
        id="OF-003", nom_produit="PIECE_A", gamme_id="GAM-A",
        quantite_cible=50, taille_lot=50,
        urgence=NiveauUrgence.CRITIQUE,
        date_lancement_souhaitee=maintenant,
        date_fin_souhaitee=maintenant + timedelta(hours=10),
        client="PSA Groupe",
        notes="Ligne client à l'arrêt.",
    ))


def sep(titre: str):
    print(f"\n{'━'*70}")
    print(f"  {titre}")
    print('━'*70)


# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":

    sep("ÉTAPE 1 — CONSTRUCTION DU PARC")
    parc = construire_parc()
    creer_ofs(parc)
    print(f"\n  {parc}")
    print(f"  OF à planifier (par priorité) :")
    for of in parc.of_a_planifier():
        print(f"    {of.id:<12} urgence={of.urgence.name:<9} "
              f"poids={of.poids_priorite}")

    # ─────────────────────────────────────────────────────────
    sep("ÉTAPE 2 — ORDONNANCEMENT INITIAL")

    moteur = MoteurOrdonnancement(
        parc=parc,
        horizon_heures=96,
        timeout_sec=20.0,
        nb_iterations_ls=300,
    )
    resultat = moteur.planifier()

    # ─────────────────────────────────────────────────────────
    sep("ÉTAPE 3 — DIAGRAMME DE GANTT")

    afficher_gantt(resultat, largeur=68, par="machine")
    afficher_planning_detaille(resultat)

    # ─────────────────────────────────────────────────────────
    sep("ÉTAPE 4 — SIMULATION PANNE FR-01 → RECALCUL")

    print("\n  🔴 Panne déclarée sur FR-01 en cours de production...")
    of_impactes = parc.declarer_panne("FR-01", note="Broche cassée en production")
    print(f"  OF suspendus : {of_impactes or 'aucun (pas encore démarré)'}")

    # Recalcul sur les OF non terminés
    print("\n  ♻️  Recalcul du planning sans FR-01...")
    moteur2 = MoteurOrdonnancement(
        parc=parc,
        horizon_heures=96,
        timeout_sec=20.0,
        nb_iterations_ls=300,
    )
    resultat2 = moteur2.planifier()

    sep("ÉTAPE 5 — GANTT APRÈS RECALCUL")
    afficher_gantt(resultat2, largeur=68, par="machine")

    # Comparaison
    sep("COMPARAISON AVANT / APRÈS PANNE")
    print(f"\n  {'Indicateur':<30} {'Avant':>10}  {'Après':>10}")
    print(f"  {'─'*54}")
    print(f"  {'Makespan (h)':<30} "
          f"{resultat.makespan_minutes//60:>9}h  "
          f"{resultat2.makespan_minutes//60:>9}h")
    print(f"  {'OF en retard':<30} "
          f"{resultat.nb_of_en_retard:>10}  "
          f"{resultat2.nb_of_en_retard:>10}")
    print(f"  {'Retard cumulé (min)':<30} "
          f"{resultat.retard_total_minutes:>10}  "
          f"{resultat2.retard_total_minutes:>10}")
    print(f"  {'Temps calcul (s)':<30} "
          f"{resultat.temps_calcul_sec:>9.3f}  "
          f"{resultat2.temps_calcul_sec:>9.3f}")

    for mid in sorted(parc.machines):
        t1 = resultat.taux_utilisation_machines.get(mid, 0)
        t2 = resultat2.taux_utilisation_machines.get(mid, 0)
        statut = "💀 EN PANNE" if mid == "FR-01" else ""
        print(f"  {'Utilisation ' + mid:<30} {t1:>9.1f}%  {t2:>9.1f}%  {statut}")

    print(f"\n  ✅ Moteur CP opérationnel — prochaine étape : couche LLM\n")
