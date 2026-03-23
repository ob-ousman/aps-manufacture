"""
demo_llm.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ARIA — Assistant IA de planification industrielle
Parc : Imprimerie & Emballage (24 machines réelles)

Scénario automatique (9 étapes) :
  1.  État global du parc
  2.  Créer OF urgent hélio (client BRASSERIE EST)
  3.  Lancer le planning initial
  4.  Panne sur HELIO-A (3h — rupture racle)
  5.  Recalcul post-panne → HELIO-B absorbe
  6.  HELIO-A réparée
  7.  Relancer le planning
  8.  Maintenance préventive GAUF-01 (nettoyage)
  9.  Explication priorisation OF-F001 vs OF-O001

Mode interactif disponible après le scénario.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import sys
from datetime import datetime, timedelta

# ── Imports projet ────────────────────────────────────────────
from models import (
    Machine, SetupConfig, GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, NiveauUrgence, CalendrierProduction, TypeQuart,
    ParcIndustriel,
)
from llm import AgentPlanification
from llm.schemas import TypeIntention

# ── Imports du parc réel (réutilise demo_reel2) ───────────────
# On importe directement les fonctions du vrai parc
import importlib.util, os, sys as _sys

def _charger_demo_reel():
    """Charge construire_parc et creer_ofs depuis demo_reel2.py."""
    # Chercher le fichier dans le répertoire courant ou parent
    for chemin in ["demo_reel2.py", "demo_reel_2.py"]:
        if os.path.exists(chemin):
            spec = importlib.util.spec_from_file_location("demo_reel2", chemin)
            mod  = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    return None

# ══════════════════════════════════════════════════════════════
# UTILITAIRES AFFICHAGE
# ══════════════════════════════════════════════════════════════

def sep_op(label: str):
    """Séparateur pour chaque message de l'opérateur."""
    print(f"\n{'━'*70}")
    print(f"  👤 OPÉRATEUR : {label}")
    print('━'*70)

def sep_section(titre: str):
    print(f"\n{'═'*70}")
    print(f"  {titre}")
    print('═'*70)

def afficher_resultat(res: dict):
    """Affiche le résultat d'une action exécutée."""
    icon = "✅" if res.get("succes") else "❌"
    print(f"\n  {icon} {res.get('message', '')}")
    for av in res.get("avertissements", []):
        print(f"  {av}")
    if res.get("recommande_planning"):
        print("  💡 Recalcul du planning recommandé.")
    if res.get("of_impactes"):
        print(f"  ⚠️  OF impactés par la panne : {res['of_impactes']}")
    if res.get("of_en_retard", 0) > 0:
        print(f"  ⚠️  {res['of_en_retard']} OF en retard — {res.get('retard_total_h',0):.1f}h cumulées")
    if not res.get("succes") and res.get("detail_technique"):
        print(f"  🔧 Détail : {res['detail_technique']}")

def traiter_et_executer(agent: AgentPlanification, message: str, force: bool = False):
    """Traite un message + exécute l'action si valide. Robuste."""
    reponse = agent.traiter(message)
    if reponse.intention in (
        TypeIntention.CONSULTER_ETAT,
        TypeIntention.CONSULTER_PLANNING,
        TypeIntention.DEMANDE_EXPLICATION,
    ):
        res = agent.executer(reponse)
        afficher_resultat(res)
    elif reponse.est_executable():
        res = agent.executer(reponse, force=force)
        afficher_resultat(res)
    else:
        print(f"\n  ⚠️  Non exécuté — erreurs :")
        for e in reponse.validation.erreurs:
            print(f"     {e}")
    return reponse


# ══════════════════════════════════════════════════════════════
# SCÉNARIO AUTOMATIQUE
# ══════════════════════════════════════════════════════════════

def run_scenario(agent: AgentPlanification):
    now = datetime.now()
    dl_urgent  = (now + timedelta(hours=20)).strftime("%d/%m/%Y %H:%M")
    dl_maint   = (now + timedelta(hours=6)).strftime("%d/%m/%Y %H:%M")

    etapes = [
        # ── 1. État ───────────────────────────────────────────
        (
            "Montre-moi l'état du parc",
            "Consultation état global — 24 machines, 9 OF en attente"
        ),

        # ── 2. Créer OF urgent ────────────────────────────────
        (
            f"Crée un OF urgent : 400 000 ETI_BOISSON_HELIO pour la BRASSERIE EST, "
            f"gamme GAM-ETI-HELIO, deadline {dl_urgent}, lots de 200 000, "
            f"référence CMD-BE-2026-44. Client en attente, ligne à l'arrêt.",
            "Création OF urgent hélio — deadline 20h"
        ),

        # ── 3. Planning initial ───────────────────────────────
        (
            "Lance le calcul du planning sur tous les OF",
            "Planning initial — 10 OF actifs"
        ),

        # ── 4. Panne HELIO-A ──────────────────────────────────
        (
            "HELIO-A vient de tomber en panne — rupture de la racle couleur n°3, "
            "durée estimée 3 heures. Machine arrêtée immédiatement.",
            "Panne critique HELIO-A — impact direct sur 4 OF hélio"
        ),

        # ── 5. Recalcul post-panne ────────────────────────────
        (
            "Relance le planning suite à la panne HELIO-A — "
            "HELIO-B doit absorber la charge",
            "Recalcul — redistribution sur HELIO-B"
        ),

        # ── 6. HELIO-A réparée ────────────────────────────────
        (
            "HELIO-A est réparée, la racle a été remplacée par le technicien, "
            "machine disponible immédiatement",
            "Résolution panne HELIO-A — retour capacité normale"
        ),

        # ── 7. Relancer planning ──────────────────────────────
        (
            "Relance le planning maintenant que HELIO-A est de retour, "
            "utilise CP-SAT pour optimiser",
            "Planning optimisé CP-SAT — 2 hélios disponibles"
        ),

        # ── 8. Maintenance GAUF-01 ────────────────────────────
        (
            f"Planifie une maintenance préventive sur GAUF-01 "
            f"le {dl_maint}, durée 90 minutes — nettoyage cylindres gaufreurs",
            "Maintenance préventive gaufreuse"
        ),

        # ── 9. Question LLM libre ─────────────────────────────
        (
            "Explique-moi pourquoi OF-F001 (FILM_SNACK) est prioritaire "
            "sur OF-O001 (ETI_SUPERMONT_OFFSET) alors que OF-O001 a "
            "une quantité bien plus importante",
            "Demande d'explication priorisation"
        ),
    ]

    for i, (message, label) in enumerate(etapes, 1):
        sep_op(f"[{i}/{len(etapes)}] {label}")
        traiter_et_executer(agent, message)

    sep_section("✅ SCÉNARIO AUTOMATIQUE TERMINÉ")
    print(f"""
  Résumé des 9 étapes :
  1.  État parc       → aperçu 24 machines + OF en attente
  2.  Créer OF urgent → ETI_BOISSON_HELIO / BRASSERIE EST
  3.  Planning init   → horizon auto-calculé, Heuristique
  4.  Panne HELIO-A   → déclaration + impact OF hélio
  5.  Recalcul panne  → redistribution sur HELIO-B
  6.  Réparation      → HELIO-A disponible
  7.  Planning optim  → CP-SAT, 2 hélios actifs
  8.  Maintenance     → GAUF-01 planifiée 90min
  9.  Explication LLM → raisonnement priorisation
    """)


# ══════════════════════════════════════════════════════════════
# BOUCLE INTERACTIVE
# ══════════════════════════════════════════════════════════════

def run_interactif(agent: AgentPlanification):
    sep_section("💬 MODE INTERACTIF — tape 'quit' pour quitter")
    print("""
  Exemples de commandes :
   • "État du parc"
   • "Crée un OF : 500 000 ETI_NGOK_OFFSET pour PAFIC, urgent, gamme GAM-OFFSET-ETI, deadline demain 18h"
   • "Panne sur OFFSET-105, durée estimée 4h"
   • "OFFSET-105 est réparé"
   • "Lance le planning avec CP-SAT"
   • "Planifie maintenance sur MAS-137A dans 2h, durée 60 minutes"
   • "Pourquoi OF-H001 est avant OF-O001 ?"
    """)

    while True:
        try:
            message = input("  Vous > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not message:
            continue
        if message.lower() in ("quit", "exit", "q", "quitter"):
            print("  Au revoir !\n")
            break
        reponse = traiter_et_executer(agent, message)
        if reponse.necessite_confirmation:
            try:
                confirm = input(f"\n  ❓ {reponse.message_confirmation} [o/n] > ").strip().lower()
                if confirm in ("o", "oui", "y", "yes"):
                    res = agent.executer(reponse, force=True)
                    afficher_resultat(res)
            except (EOFError, KeyboardInterrupt):
                break


# ══════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    sep_section("🏭 ARIA — PLANIFICATEUR INDUSTRIEL IA — Imprimerie & Emballage")

    # ── Charger le vrai parc imprimerie ──────────────────────
    import os
    mod = _charger_demo_reel()
    if mod:
        print("  ✅ Parc réel chargé depuis demo_reel2.py")
        parc = mod.construire_parc(horizon_jours=90)
        mod.creer_ofs(parc)
    else:
        # Fallback : parc minimal si demo_reel2.py introuvable
        print("  ⚠️  demo_reel2.py non trouvé — parc de fallback utilisé")
        from demo_reel_2 import construire_parc, creer_ofs
        parc = construire_parc(horizon_jours=90)
        creer_ofs(parc)

    print(f"\n  Parc : {parc.nom}")
    print(f"  {len(parc.machines)} machines / {len(parc.gammes)} gammes / "
          f"{len(parc.ordres_fabrication)} OF")
    print(f"  Backend ARIA : {'API Anthropic' if os.environ.get('ANTHROPIC_API_KEY') else 'Mode mock (ANTHROPIC_API_KEY non définie)'}")

    # ── Initialiser ARIA ─────────────────────────────────────
    agent = AgentPlanification(parc)

    mode = sys.argv[1] if len(sys.argv) > 1 else "scenario"

    if mode == "interactif":
        run_interactif(agent)
    else:
        run_scenario(agent)
        # Proposer mode interactif
        try:
            rep = input("\n  Continuer en mode interactif ? [o/n] > ").strip().lower()
            if rep in ("o", "oui", "y"):
                run_interactif(agent)
        except (EOFError, KeyboardInterrupt):
            pass

    print("\n  ARIA terminé.\n")