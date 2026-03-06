"""
demo_aleas.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Simulation complète des aléas du monde réel :

  Scénario 1 — Planning initial (pas d'aléa)
  Scénario 2 — Panne FR-01 pendant 3h → recalcul
  Scénario 3 — FR-01 revient, mais TO-01 tombe en panne 2h → recalcul
  Scénario 4 — Maintenance préventive planifiée + sous-capacité FR-02
  Scénario 5 — Résolution anticipée de la panne (maintenance plus courte)
  Comparatif final : makespan et retards à chaque étape
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from datetime import datetime, timedelta
import copy

from models import (
    Machine, SetupConfig,
    GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, NiveauUrgence,
    CalendrierProduction, TypeQuart,
    ParcIndustriel, SeveriteAlea, TypeAlea,
)
from solver import MoteurOrdonnancement, afficher_gantt, afficher_planning_detaille


# ─────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────

MAINTENANT = datetime.now().replace(second=0, microsecond=0)


def sep(titre: str, car: str = "━"):
    print(f"\n{car*70}")
    print(f"  {titre}")
    print(car * 70)


def mini_sep(titre: str):
    print(f"\n  {'─'*64}")
    print(f"  {titre}")
    print(f"  {'─'*64}")


def construire_parc_frais() -> ParcIndustriel:
    """Reconstruit un parc propre (sans aléas) pour chaque scénario."""
    parc = ParcIndustriel(nom="Atelier Mécanique Précision")

    setup_cnc = SetupConfig(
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
        quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM], setup=setup_cnc,
    ))
    parc.ajouter_machine(Machine(
        id="FR-02", nom="Fraiseuse CNC #2", type_machine="fraiseuse_cnc",
        vitesse_production=10.0, arret_inter_quart=True,
        quarts_autorises=list(TypeQuart), setup=setup_cnc,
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

    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-A", nom_produit="PIECE_A", version="v2",
        operations=[
            Operation(10, "Fraisage ébauche",     TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Tournage finition",    TypeOperation.USINAGE, ["TO-01"]),
            Operation(30, "Contrôle dimensionnel",TypeOperation.CONTROLE, ["CT-01"]),
        ]
    ))
    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-B", nom_produit="PIECE_B", version="v1",
        operations=[
            Operation(10, "Fraisage complet", TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Contrôle visuel",  TypeOperation.CONTROLE, ["CT-01"]),
        ]
    ))

    parc.calendrier = CalendrierProduction(
        date_debut=MAINTENANT.date(),
        date_fin=(MAINTENANT + timedelta(days=5)).date(),
        quarts_actifs=list(TypeQuart),
    )

    # OF identiques pour tous les scénarios
    for of in [
        OrdreFabrication(
            id="OF-001", nom_produit="PIECE_A", gamme_id="GAM-A",
            quantite_cible=120, taille_lot=60, urgence=NiveauUrgence.NORMAL,
            date_lancement_souhaitee=MAINTENANT + timedelta(hours=1),
            date_fin_souhaitee=MAINTENANT + timedelta(hours=48),
            client="Renault SAS",
        ),
        OrdreFabrication(
            id="OF-002", nom_produit="PIECE_B", gamme_id="GAM-B",
            quantite_cible=80, taille_lot=40, urgence=NiveauUrgence.URGENT,
            date_lancement_souhaitee=MAINTENANT,
            date_fin_souhaitee=MAINTENANT + timedelta(hours=20),
            client="Airbus", parallelisme_force=True,
        ),
        OrdreFabrication(
            id="OF-003", nom_produit="PIECE_A", gamme_id="GAM-A",
            quantite_cible=50, taille_lot=50, urgence=NiveauUrgence.CRITIQUE,
            date_lancement_souhaitee=MAINTENANT,
            date_fin_souhaitee=MAINTENANT + timedelta(hours=10),
            client="PSA Groupe",
        ),
    ]:
        parc.ajouter_of(of)

    return parc


def planifier(parc: ParcIndustriel, label: str = "") -> dict:
    moteur = MoteurOrdonnancement(parc=parc, horizon_heures=120,
                                   timeout_sec=15, nb_iterations_ls=200)
    r = moteur.planifier()
    return {
        "label":      label,
        "makespan_h": round(r.makespan_minutes / 60, 1),
        "retard_h":   round(r.retard_total_minutes / 60, 1),
        "of_retard":  r.nb_of_en_retard,
        "calcul_ms":  round(r.temps_calcul_sec * 1000, 1),
        "taux":       r.taux_utilisation_machines,
        "resultat":   r,
    }


# ─────────────────────────────────────────────────────────────
# SCÉNARIO 0 — Référence (aucun aléa)
# ─────────────────────────────────────────────────────────────
sep("SCÉNARIO 0 — Planning de référence (aucun aléa)")
parc0 = construire_parc_frais()
s0 = planifier(parc0, "Référence (pas d'aléa)")
afficher_gantt(s0["resultat"], largeur=64, par="machine")


# ─────────────────────────────────────────────────────────────
# SCÉNARIO 1 — Panne FR-01 pendant 3h
# ─────────────────────────────────────────────────────────────
sep("SCÉNARIO 1 — Panne FR-01 · durée estimée : 3h (180 min)")

parc1 = construire_parc_frais()
heure_panne = MAINTENANT + timedelta(minutes=30)

alea1, of_impactes = parc1.declarer_panne(
    machine_id="FR-01",
    duree_estimee_min=180,
    debut=heure_panne,
    severite=SeveriteAlea.MAJEURE,
    note="Broche cassée — remplacement en cours",
)

print(f"\n  🔴 {alea1}")
print(f"  Machine dispo à nouveau : {alea1.fin_estimee.strftime('%H:%M')}")
print(f"  OF suspendus            : {of_impactes or 'aucun (pas encore démarrés)'}")
print(f"\n  ♻️  Recalcul du planning avec FR-01 bloquée jusqu'à {alea1.fin_estimee.strftime('%H:%M')}...")

s1 = planifier(parc1, "Panne FR-01 3h")
afficher_gantt(s1["resultat"], largeur=64, par="machine")


# ─────────────────────────────────────────────────────────────
# SCÉNARIO 2 — FR-01 revient, mais TO-01 tombe (2h)
#              et FR-01 tombe une 2e fois (1h) plus tard
# ─────────────────────────────────────────────────────────────
sep("SCÉNARIO 2 — Pannes en cascade : TO-01 (2h) + FR-01 rechute (1h)")

parc2 = construire_parc_frais()

# Panne TO-01 qui démarre dans 1h
alea_to, _ = parc2.declarer_panne(
    machine_id="TO-01",
    duree_estimee_min=120,
    debut=MAINTENANT + timedelta(hours=1),
    severite=SeveriteAlea.MODEREE,
    note="Vibrations anormales — diagnostic en cours",
)
# Rechute FR-01 dans 4h (après réparation initiale)
alea_fr_bis, _ = parc2.declarer_panne(
    machine_id="FR-01",
    duree_estimee_min=60,
    debut=MAINTENANT + timedelta(hours=4),
    severite=SeveriteAlea.MINEURE,
    note="Jeu résiduel broche — reprise de serrage",
)

mini_sep("Aléas injectés")
parc2.registre_aleas.resume()

print(f"\n  ♻️  Recalcul avec 2 pannes simultanées...")
s2 = planifier(parc2, "Pannes cascade TO-01 + FR-01 bis")
afficher_gantt(s2["resultat"], largeur=64, par="machine")


# ─────────────────────────────────────────────────────────────
# SCÉNARIO 3 — Maintenance préventive planifiée + sous-capacité
# ─────────────────────────────────────────────────────────────
sep("SCÉNARIO 3 — Maintenance préventive (TO-01 lundi 7h-9h) + FR-02 à 70%")

parc3 = construire_parc_frais()

# Maintenance TO-01 tous les lundis matin
aleas_maint = parc3.planifier_maintenance(
    machine_id="TO-01",
    debut=MAINTENANT + timedelta(hours=2),   # Prochain lundi matin simulé
    duree_min=120,
    description="Graissage + vérification CN — contrat maintenance",
    recurrente=False,
)
print(f"\n  🔧 Maintenance planifiée sur TO-01 : {aleas_maint[0]}")

# FR-02 sous-capacité (outil usé, attend livraison)
alea_cap = parc3.registre_aleas.declarer_sous_capacite(
    machine_id="FR-02",
    debut=MAINTENANT,
    duree_min=240,
    facteur_vitesse=0.70,
    description="Fraise carbure usée — commande de remplacement passée",
)
print(f"  ⚠️  Sous-capacité FR-02 : {alea_cap}")
print(f"       → vitesse réduite à 70% pendant 4h")

# Adapter la vitesse dans le modèle machine pour ce scénario
parc3.get_machine("FR-02").vitesse_production *= 0.70

print(f"\n  ♻️  Recalcul avec maintenance + sous-capacité...")
s3 = planifier(parc3, "Maintenance TO-01 + sous-capacité FR-02")
afficher_gantt(s3["resultat"], largeur=64, par="machine")


# ─────────────────────────────────────────────────────────────
# SCÉNARIO 4 — Résolution anticipée (panne réparée plus vite)
# ─────────────────────────────────────────────────────────────
sep("SCÉNARIO 4 — Panne FR-01 estimée 4h · résolue en 1h30 (surprise positive)")

parc4 = construire_parc_frais()

# Déclarer une panne estimée à 4h
alea_long, _ = parc4.declarer_panne(
    machine_id="FR-01",
    duree_estimee_min=240,
    debut=MAINTENANT,
    severite=SeveriteAlea.MAJEURE,
    note="Panne hydraulique — attente technicien",
)

print(f"\n  🔴 Panne déclarée : {alea_long}")
print(f"     Fin estimée   : {alea_long.fin_estimee.strftime('%H:%M')} "
      f"(dans {alea_long.duree_estimee_min}min)")

s4a = planifier(parc4, "Panne FR-01 estimée 4h")
print(f"\n  → Planning A : makespan {s4a['makespan_h']}h, "
      f"{s4a['of_retard']} OF en retard")

# Surprise : technicien répare en 1h30 seulement
fin_reelle = MAINTENANT + timedelta(minutes=90)
parc4.resoudre_panne(
    machine_id="FR-01",
    fin_reelle=fin_reelle,
    notes="Technicien Bosch sur site — joint hydraulique remplacé en 1h30",
)

print(f"\n  ✅ Réparation terminée à {fin_reelle.strftime('%H:%M')} "
      f"(1h30 au lieu de 4h estimées)")
print(f"  ♻️  Recalcul avec fin de panne réelle...")

s4b = planifier(parc4, "Panne FR-01 résolue en 1h30")
afficher_gantt(s4b["resultat"], largeur=64, par="machine")

print(f"\n  Gain obtenu par la résolution anticipée :")
print(f"    Makespan   : {s4a['makespan_h']}h → {s4b['makespan_h']}h "
      f"({s4a['makespan_h'] - s4b['makespan_h']:.1f}h récupérées)")
print(f"    OF retard  : {s4a['of_retard']} → {s4b['of_retard']}")
print(f"    Retard cum : {s4a['retard_h']}h → {s4b['retard_h']}h")


# ─────────────────────────────────────────────────────────────
# TABLEAU COMPARATIF FINAL
# ─────────────────────────────────────────────────────────────
sep("TABLEAU COMPARATIF — TOUS SCÉNARIOS", car="═")

scenarios = [s0, s1, s2, s3, s4a, s4b]

print(f"\n  {'Scénario':<38} {'Makespan':>9} {'OF retard':>10} "
      f"{'Retard cum':>11} {'Calcul':>9}")
print(f"  {'─'*80}")

for s in scenarios:
    retard_flag = " 🔴" if s['of_retard'] > 0 else " ✅"
    print(
        f"  {s['label']:<38} "
        f"{s['makespan_h']:>7.1f}h "
        f"{s['of_retard']:>10}{retard_flag}"
        f"{s['retard_h']:>8.1f}h "
        f"{s['calcul_ms']:>8.1f}ms"
    )

print(f"\n  Taux utilisation machines (Référence vs pire cas) :")
print(f"  {'Machine':<10} {'Référence':>12} {'Panne cascade':>15}")
for mid in sorted(parc0.machines):
    t_ref  = s0["taux"].get(mid, 0)
    t_pire = s2["taux"].get(mid, 0)
    delta  = t_pire - t_ref
    fleche = ("↑" if delta > 5 else "↓" if delta < -5 else "→")
    print(f"  {mid:<10} {t_ref:>10.1f}%  {t_pire:>12.1f}%  {fleche} {abs(delta):.1f}pt")

# Bilan du registre des aléas du dernier parc
sep("REGISTRE DES ALÉAS — BILAN FINAL (scénario 4)", car="─")
parc4.registre_aleas.resume()

print(f"\n  📊 Taux de disponibilité FR-01 (scénario 4) : "
      f"{parc4.registre_aleas.taux_disponibilite('FR-01', fenetre_heures=8):.1f}%")

print(f"\n{'═'*70}")
print(f"  ✅ Système d'aléas opérationnel — prochaine étape : couche LLM")
print(f"{'═'*70}\n")
