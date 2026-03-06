"""
demo_llm.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Démonstration de la couche LLM en mode conversation.

Lance une séquence de messages simulant un opérateur de production,
puis ouvre une boucle interactive (si souhaité).

Scénario simulé :
  1.  État global du parc
  2.  Créer un OF urgent pour Airbus
  3.  Déclarer une panne sur FR-01 (2h estimées)
  4.  Lancer le recalcul du planning
  5.  FR-01 réparée en 1h → résoudre la panne
  6.  Relancer le planning
  7.  Question libre en langage naturel
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import sys
from datetime import datetime, timedelta

from models import (
    Machine, SetupConfig, GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, NiveauUrgence, CalendrierProduction, TypeQuart,
    ParcIndustriel,
)
from llm import AgentPlanification


# ─────────────────────────────────────────────────────────────
# Construction du parc de démo
# ─────────────────────────────────────────────────────────────

def construire_parc() -> ParcIndustriel:
    parc = ParcIndustriel(nom="Atelier Mécanique Précision")
    setup = SetupConfig(
        temps_defaut_min=30,
        matrice_changement={
            "PIECE_A": {"PIECE_B": 20},
            "PIECE_B": {"PIECE_A": 20},
        }
    )
    parc.ajouter_machine(Machine(
        id="FR-01", nom="Fraiseuse CNC #1", type_machine="fraiseuse_cnc",
        vitesse_production=12.0, arret_inter_quart=True,
        quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM], setup=setup,
    ))
    parc.ajouter_machine(Machine(
        id="FR-02", nom="Fraiseuse CNC #2", type_machine="fraiseuse_cnc",
        vitesse_production=10.0, arret_inter_quart=True,
        quarts_autorises=list(TypeQuart), setup=setup,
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
            Operation(10, "Fraisage ébauche", TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Tournage finition", TypeOperation.USINAGE, ["TO-01"]),
            Operation(30, "Contrôle dimensionnel", TypeOperation.CONTROLE, ["CT-01"]),
        ]
    ))
    parc.ajouter_gamme(GammeOperatoire(
        id="GAM-B", nom_produit="PIECE_B", version="v1",
        operations=[
            Operation(10, "Fraisage complet", TypeOperation.USINAGE,
                      ["FR-01", "FR-02"], parallelisme_autorise=True),
            Operation(20, "Contrôle visuel", TypeOperation.CONTROLE, ["CT-01"]),
        ]
    ))
    parc.calendrier = CalendrierProduction(
        date_debut=datetime.now().date(),
        date_fin=(datetime.now() + timedelta(days=5)).date(),
        quarts_actifs=list(TypeQuart),
    )
    # OF préexistants
    now = datetime.now()
    parc.ajouter_of(OrdreFabrication(
        id="OF-001", nom_produit="PIECE_A", gamme_id="GAM-A",
        quantite_cible=120, taille_lot=60, urgence=NiveauUrgence.NORMAL,
        date_lancement_souhaitee=now, date_fin_souhaitee=now + timedelta(hours=48),
        client="Renault SAS",
    ))
    parc.ajouter_of(OrdreFabrication(
        id="OF-002", nom_produit="PIECE_B", gamme_id="GAM-B",
        quantite_cible=80, taille_lot=40, urgence=NiveauUrgence.URGENT,
        date_lancement_souhaitee=now, date_fin_souhaitee=now + timedelta(hours=20),
        client="PSA Groupe",
    ))
    return parc


# ─────────────────────────────────────────────────────────────
# Helpers d'affichage
# ─────────────────────────────────────────────────────────────

def sep(titre: str):
    print(f"\n{'━'*68}")
    print(f"  👤 OPÉRATEUR : {titre}")
    print('━'*68)


def afficher_resultat(res: dict):
    succes_icon = "✅" if res.get("succes") else "❌"
    print(f"\n  {succes_icon} {res.get('message', '')}")
    if res.get("recommande_planning"):
        print("  💡 Recalcul du planning recommandé.")
    if res.get("of_impactes"):
        print(f"  ⚠️  OF impactés : {res['of_impactes']}")
    if res.get("of_en_retard", 0) > 0:
        print(f"  ⚠️  {res['of_en_retard']} OF en retard — retard cumulé : {res.get('retard_total_h', 0)}h")


# ─────────────────────────────────────────────────────────────
# SCÉNARIO AUTOMATIQUE
# ─────────────────────────────────────────────────────────────

def run_scenario(agent: AgentPlanification):
    now = datetime.now()
    deadline_urgente = (now + timedelta(hours=18)).strftime("%d/%m/%Y %H:%M")
    deadline_maint   = (now + timedelta(hours=3)).strftime("%d/%m/%Y %H:%M")

    etapes = [
        (
            "Montre-moi l'état du parc",
            "Consultation de l'état global"
        ),
        (
            f"Crée un OF urgent : 160 PIECE_B pour Airbus, "
            f"deadline {deadline_urgente}, référence CMD-AIR-2026-88, lots de 80",
            "Création OF urgent"
        ),
        (
            "Lance le calcul du planning sur 72h",
            "Ordonnancement initial"
        ),
        (
            "Panne sur FR-01, durée estimée 2 heures, broche endommagée",
            "Déclaration panne"
        ),
        (
            "Relance le planning suite à la panne",
            "Recalcul après panne"
        ),
        (
            "FR-01 est réparée, joint changé par le technicien",
            "Résolution panne"
        ),
        (
            "Relance le planning maintenant que FR-01 est de retour",
            "Recalcul après réparation"
        ),
        (
            f"Planifie une maintenance préventive sur TO-01 le {deadline_maint}, durée 90 minutes",
            "Maintenance préventive"
        ),
        (
            "Explique-moi pourquoi OF-001 est moins prioritaire que OF-002",
            "Question d'explication"
        ),
    ]

    for message, label in etapes:
        sep(message)
        reponse = agent.traiter(message)
        if reponse.est_executable():
            res = agent.executer(reponse)
            afficher_resultat(res)
        elif reponse.intention in (
            TypeIntention.CONSULTER_ETAT,
            TypeIntention.DEMANDE_EXPLICATION,
            TypeIntention.CONSULTER_PLANNING,
        ):
            agent.executer(reponse)
        else:
            print(f"\n  ⚠️  Non exécuté : {reponse.validation.erreurs}")

    print(f"\n{'═'*68}")
    print("  ✅ Scénario automatique terminé")
    print(f"{'═'*68}\n")


# ─────────────────────────────────────────────────────────────
# BOUCLE INTERACTIVE
# ─────────────────────────────────────────────────────────────

def run_interactif(agent: AgentPlanification):
    from llm.schemas import TypeIntention
    print(f"\n{'═'*68}")
    print("  💬 MODE INTERACTIF — tape 'quit' pour quitter")
    print(f"{'═'*68}")
    print("  Exemples de commandes :")
    print("   • Crée un OF : 200 PIECE_A pour BMW, urgent, deadline demain 18h")
    print("   • Panne sur FR-02, durée estimée 3h")
    print("   • FR-02 est réparée")
    print("   • Lance le planning")
    print("   • État du parc\n")

    while True:
        try:
            message = input("  Vous > ").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if not message:
            continue
        if message.lower() in ("quit", "exit", "q"):
            print("  Au revoir !\n")
            break

        reponse = agent.traiter(message)
        if reponse.est_executable():
            res = agent.executer(reponse)
            afficher_resultat(res)
        elif reponse.intention in (
            TypeIntention.CONSULTER_ETAT,
            TypeIntention.DEMANDE_EXPLICATION,
            TypeIntention.CONSULTER_PLANNING,
        ):
            agent.executer(reponse)
        elif reponse.necessite_confirmation:
            confirm = input(f"\n  ❓ {reponse.message_confirmation} [o/n] > ").strip().lower()
            if confirm in ("o", "oui", "y", "yes"):
                res = agent.executer(reponse, force=True)
                afficher_resultat(res)
        else:
            if reponse.validation.erreurs:
                print(f"\n  ❌ Action bloquée :")
                for e in reponse.validation.erreurs:
                    print(f"     {e}")


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    from llm.schemas import TypeIntention

    print(f"\n{'═'*68}")
    print("  🏭 PLANIFICATEUR INDUSTRIEL IA — démarrage")
    print(f"{'═'*68}")

    parc = construire_parc()
    agent = AgentPlanification(parc)

    mode = sys.argv[1] if len(sys.argv) > 1 else "scenario"

    if mode == "interactif":
        run_interactif(agent)
    else:
        run_scenario(agent)
        # Proposer le mode interactif après le scénario
        try:
            rep = input("\n  Continuer en mode interactif ? [o/n] > ").strip().lower()
            if rep in ("o", "oui", "y"):
                run_interactif(agent)
        except (EOFError, KeyboardInterrupt):
            pass
