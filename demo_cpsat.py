"""
demo_cpsat.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Comparaison Heuristique vs CP-SAT sur le même problème.

Teste également :
  - La robustesse du modèle avec aléas injectés
  - Le comportement à la limite (timeout court)
  - La transition automatique OR-Tools → stub
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from datetime import datetime, timedelta
import time
import argparse

from models import (
    Machine, SetupConfig, GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, NiveauUrgence, CalendrierProduction, TypeQuart,
    ParcIndustriel, SeveriteAlea,
)
from solver import (
    MoteurOrdonnancement, MoteurOrdonnanCPSAT,
    afficher_gantt, afficher_planning_detaille,
    ORTOOLS_AVAILABLE, CPSAT_BACKEND,
)


MAINTENANT = datetime.now().replace(second=0, microsecond=0)


def sep(titre: str, car: str = "━"):
    print(f"\n{car*68}")
    print(f"  {titre}")
    print(car*68)


def construire_parc() -> ParcIndustriel:
    parc = ParcIndustriel(nom="Atelier Précision")

    setup = SetupConfig(
        temps_defaut_min=30,
        matrice_changement={
            "PIECE_A": {"PIECE_B": 20, "PIECE_C": 45},
            "PIECE_B": {"PIECE_A": 20, "PIECE_C": 25},
            "PIECE_C": {"PIECE_A": 45, "PIECE_B": 25},
        }
    )
    parc.ajouter_machine(Machine(
        id="FR-01", nom="Fraiseuse CNC #1", type_machine="fraiseuse_cnc",
        vitesse_production=12.0, arret_inter_quart=True,
        quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM], setup=setup,
    ))
    parc.ajouter_machine(Machine(
        id="FR-02", nom="Fraiseuse CNC #2", type_machine="fraiseuse_cnc",
        vitesse_production=10.0, arret_inter_quart=False,
        quarts_autorises=list(TypeQuart), setup=setup,
    ))
    parc.ajouter_machine(Machine(
        id="TO-01", nom="Tour CN", type_machine="tour_cn",
        vitesse_production=18.0, arret_inter_quart=False,
        quarts_autorises=list(TypeQuart),
        setup=SetupConfig(temps_defaut_min=15),
    ))
    parc.ajouter_machine(Machine(
        id="CT-01", nom="Contrôle", type_machine="controle",
        vitesse_production=30.0, arret_inter_quart=True,
        quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM],
        setup=SetupConfig(temps_defaut_min=5),
    ))

    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-A", nom_produit="PIECE_A",
        operations=[
            Operation(10, "Fraisage ébauche",  TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Tournage finition", TypeOperation.USINAGE, ["TO-01"]),
            Operation(30, "Contrôle",          TypeOperation.CONTROLE, ["CT-01"]),
        ]
    ))
    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-B", nom_produit="PIECE_B",
        operations=[
            Operation(10, "Fraisage complet", TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Contrôle",         TypeOperation.CONTROLE, ["CT-01"]),
        ]
    ))
    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-C", nom_produit="PIECE_C",
        operations=[
            Operation(10, "Fraisage fin",     TypeOperation.USINAGE, ["FR-01"]),
            Operation(20, "Tournage précis",  TypeOperation.USINAGE, ["TO-01"]),
            Operation(30, "Contrôle strict",  TypeOperation.CONTROLE, ["CT-01"]),
        ]
    ))

    parc.calendrier = CalendrierProduction(
        date_debut=MAINTENANT.date(),
        date_fin=(MAINTENANT + timedelta(days=5)).date(),
        quarts_actifs=list(TypeQuart),
    )
    return parc


def creer_ofs(parc: ParcIndustriel):
    """Jeu d'OF varié : mix de priorités, produits, délais."""
    now = MAINTENANT
    ofs = [
        OrdreFabrication(
            id="OF-001", nom_produit="PIECE_A", gamme_id="GAM-A",
            quantite_cible=120, taille_lot=60,
            urgence=NiveauUrgence.NORMAL,
            date_lancement_souhaitee=now,
            date_fin_souhaitee=now + timedelta(hours=48),
            client="Renault SAS",
        ),
        OrdreFabrication(
            id="OF-002", nom_produit="PIECE_B", gamme_id="GAM-B",
            quantite_cible=80, taille_lot=40,
            urgence=NiveauUrgence.URGENT,
            date_lancement_souhaitee=now,
            date_fin_souhaitee=now + timedelta(hours=20),
            client="Airbus", parallelisme_force=True,
        ),
        OrdreFabrication(
            id="OF-003", nom_produit="PIECE_A", gamme_id="GAM-A",
            quantite_cible=50, taille_lot=50,
            urgence=NiveauUrgence.CRITIQUE,
            date_lancement_souhaitee=now,
            date_fin_souhaitee=now + timedelta(hours=10),
            client="PSA Groupe",
        ),
        OrdreFabrication(
            id="OF-004", nom_produit="PIECE_C", gamme_id="GAM-C",
            quantite_cible=30, taille_lot=30,
            urgence=NiveauUrgence.ELEVE,
            date_lancement_souhaitee=now + timedelta(hours=5),
            date_fin_souhaitee=now + timedelta(hours=36),
            client="BMW",
        ),
    ]
    for of in ofs:
        parc.ajouter_of(of)


# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Démonstration compare solveurs (heuristique vs CP-SAT)"
    )
    parser.add_argument(
        "--engine",
        choices=["heuristic", "cpsat", "both"],
        default="both",
        help="quel solveur exécuter (par défaut : both)"
    )
    args = parser.parse_args()

    sep("BACKEND CP-SAT")
    print(f"\n  OR-Tools disponible : {'✅ OUI' if ORTOOLS_AVAILABLE else '❌ NON (stub pur Python)'}")
    print(f"  Backend actif       : {CPSAT_BACKEND.upper()}")
    if not ORTOOLS_AVAILABLE:
        print("  → Pour OR-Tools : pip install ortools")
        print("  → Le stub Python produit des résultats valides mais sous-optimaux")

    # ─────────────────────────────────────────────────────────
    sep("SCÉNARIO A — Problème de base (4 OF, 4 machines, 3 produits)")

    r_h = r_c = None
    t_h = t_c = None

    if args.engine in ("heuristic", "both"):
        parc_h = construire_parc(); creer_ofs(parc_h)
        print("\n  ── Solver heuristique ──")
        t0 = time.perf_counter()
        moteur_h = MoteurOrdonnancement(parc_h, horizon_heures=96,
                                        nb_iterations_ls=500)
        r_h = moteur_h.planifier()
        t_h = time.perf_counter() - t0

    if args.engine in ("cpsat", "both"):
        parc_c = construire_parc(); creer_ofs(parc_c)
        print("\n  ── Solver CP-SAT ──")
        t0 = time.perf_counter()
        moteur_c = MoteurOrdonnanCPSAT(parc_c, horizon_heures=96,
                                        timeout_sec=30)
        r_c = moteur_c.planifier()
        t_c = time.perf_counter() - t0

    if args.engine in ("heuristic", "both"):
        sep("GANTT — Heuristique", car="─")
        afficher_gantt(r_h, largeur=64, par="machine")

    if args.engine in ("cpsat", "both"):
        sep("GANTT — CP-SAT", car="─")
        afficher_gantt(r_c, largeur=64, par="machine")

    # ─────────────────────────────────────────────────────────
    if args.engine == "both":
        sep("COMPARATIF SCÉNARIO A")
        print(f"\n  {'Métrique':<35} {'Heuristique':>12}  {'CP-SAT':>12}")
        print(f"  {'─'*62}")
        mk_h = r_h.makespan_minutes; mk_c = r_c.makespan_minutes
        gain = mk_h - mk_c
        print(f"  {'Makespan':<35} {mk_h//60:>9}h{mk_h%60:02d}m  {mk_c//60:>9}h{mk_c%60:02d}m  {'↑ +'+str(gain)+'min' if gain>0 else '='}")
        print(f"  {'OF en retard':<35} {r_h.nb_of_en_retard:>12}  {r_c.nb_of_en_retard:>12}")
        print(f"  {'Retard cumulé (min)':<35} {r_h.retard_total_minutes:>12}  {r_c.retard_total_minutes:>12}")
        print(f"  {'Temps calcul':<35} {t_h*1000:>10.1f}ms  {t_c*1000:>10.1f}ms")
        print(f"\n  Utilisation machines :")
        print(f"  {'Machine':<10} {'Heuristique':>12}  {'CP-SAT':>12}  {'Δ':>8}")
        for mid in sorted(parc_h.machines):
            th = r_h.taux_utilisation_machines.get(mid, 0)
            tc = r_c.taux_utilisation_machines.get(mid, 0)
            delta = tc - th
            arrow = "↑" if delta > 2 else ("↓" if delta < -2 else "≈")
            print(f"  {mid:<10} {th:>10.1f}%  {tc:>10.1f}%  {arrow}{abs(delta):.1f}pt")

    if args.engine in ("cpsat", "both"):
        # ─────────────────────────────────────────────────────────
        sep("SCÉNARIO B — Avec aléas (panne FR-01 2h + maintenance TO-01)")

        parc_b = construire_parc(); creer_ofs(parc_b)

        parc_b.declarer_panne(
            "FR-01", duree_estimee_min=120,
            debut=MAINTENANT + timedelta(minutes=30),
            severite=SeveriteAlea.MODEREE,
            note="Broche endommagée",
        )
        parc_b.planifier_maintenance(
            "TO-01",
            debut=MAINTENANT + timedelta(hours=2),
            duree_min=90,
            description="Graissage préventif",
        )

        print("\n  Aléas injectés :")
        parc_b.registre_aleas.resume()

        print("\n  ── CP-SAT avec aléas ──")
        moteur_b = MoteurOrdonnanCPSAT(parc_b, horizon_heures=96, timeout_sec=30)
        r_b = moteur_b.planifier()

        afficher_gantt(r_b, largeur=64, par="machine")

        print(f"\n  Scénario de base vs avec aléas (CP-SAT) :")
        print(f"    Makespan  : {r_c.makespan_minutes//60}h → {r_b.makespan_minutes//60}h "
              f"(+{r_b.makespan_minutes - r_c.makespan_minutes}min d'impact)")
        print(f"    OF retard : {r_c.nb_of_en_retard} → {r_b.nb_of_en_retard}")

        # ─────────────────────────────────────────────────────────
        sep("SCÉNARIO C — Timeout court (5s) → faisable vs optimal")

        parc_t = construire_parc(); creer_ofs(parc_t)

        print("\n  ── CP-SAT timeout=5s ──")
        moteur_t = MoteurOrdonnanCPSAT(parc_t, horizon_heures=96, timeout_sec=5)
        r_t = moteur_t.planifier()

        print(f"\n  Qualité solution avec timeout réduit :")
        print(f"    Makespan  : {r_t.makespan_minutes//60}h{r_t.makespan_minutes%60:02d}m "
              f"(référence 30s : {r_c.makespan_minutes//60}h{r_c.makespan_minutes%60:02d}m)")
    print(f"    Stratégie : {r_t.strategie_utilisee}")

    # ─────────────────────────────────────────────────────────
    sep("BILAN FINAL", car="═")
    print(f"""
  Architecture solver :
  ┌─────────────────────────────────────────────────────┐
  │  MoteurOrdonnanCPSAT (nouveau, exact)               │
  │    ├─ ModeleCPSAT.construire()                      │
  │    │    ├─ C1 : Précédences opératoires             │
  │    │    ├─ C2 : No-overlap machines                 │
  │    │    ├─ C3 : Fenêtres de quart                   │
  │    │    ├─ C4 : Indisponibilités (aléas)            │
  │    │    ├─ C5 : Affectation unique machine          │
  │    │    ├─ C6 : Temps de setup séquence             │
  │    │    └─ Obj: Σ poids × retard + makespan        │
  │    └─ Backend : {CPSAT_BACKEND.upper():<10}                         │
  │                                                     │
  │  MoteurOrdonnancement (heuristique, fallback)       │
  │    └─ Priority Dispatching + Local Search           │
  └─────────────────────────────────────────────────────┘

  Pour basculer sur OR-Tools :
    pip install ortools
    # Le backend s'active automatiquement au prochain import
""")
