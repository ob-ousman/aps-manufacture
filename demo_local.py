"""
demo_local.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Outil de test local — sans API, sans navigateur.
Utilise les données réelles de parc_defaut.py.

Usage :
    python demo_local.py          → menu interactif
    python demo_local.py 1        → solver heuristique
    python demo_local.py 2        → solver CP-SAT
    python demo_local.py 3        → scénario aléas
    python demo_local.py 4        → agent MIRA (chat terminal)
    python demo_local.py all      → tout enchaîner
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import sys, os, time, io
from contextlib import redirect_stdout
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# ══════════════════════════════════════════════════════════════
# TERMINAL
# ══════════════════════════════════════════════════════════════

class C:
    RESET  = "\033[0m";  BOLD  = "\033[1m";  DIM   = "\033[2m"
    GREEN  = "\033[92m"; YELLOW= "\033[93m"; RED   = "\033[91m"
    BLUE   = "\033[94m"; CYAN  = "\033[96m"

def ok(m):    print(f"  {C.GREEN}✅ {m}{C.RESET}")
def warn(m):  print(f"  {C.YELLOW}⚠️  {m}{C.RESET}")
def err(m):   print(f"  {C.RED}❌ {m}{C.RESET}")
def info(m):  print(f"  {C.CYAN}ℹ️  {m}{C.RESET}")
def sep():    print(f"  {C.DIM}{'─'*56}{C.RESET}")
def titre(t): print(f"\n{C.BOLD}{C.BLUE}{'═'*60}\n  {t}\n{'═'*60}{C.RESET}")


def _silencieux(fn, *args, **kwargs):
    """Exécute fn() en supprimant son stdout — seul notre affichage reste visible."""
    with redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


# ══════════════════════════════════════════════════════════════
# CHARGEMENT DU PARC
# ══════════════════════════════════════════════════════════════

def charger_parc():
    # Chercher parc_defaut.py à la racine ET dans data/
    for extra in (os.path.join(ROOT, "data"), ROOT):
        if extra not in sys.path:
            sys.path.insert(0, extra)

    for module_name in ("parc_defaut", "demo_reel_gantt"):
        try:
            mod = __import__(module_name)
            parc = mod.construire_parc()
            mod.creer_ofs(parc)
            ok(f"Parc '{parc.nom}' — "
               f"{len(parc.machines)} machines · "
               f"{len(parc.gammes)} gammes · "
               f"{len(parc.ordres_fabrication)} OF")
            return parc
        except ImportError:
            continue
    err("parc_defaut.py introuvable — vérifie data/parc_defaut.py")
    sys.exit(1)


def _afficher_resume(resultat, elapsed):
    """Affichage compact : métriques clés + Gantt ASCII."""
    from solver.structures import StatutTache
    from solver.gantt import afficher_gantt

    planif   = [t for t in resultat.taches if t.statut == StatutTache.PLANIFIEE]
    bloquees = [t for t in resultat.taches if t.statut == StatutTache.BLOQUEE]
    retard_c = f"{C.RED}{resultat.nb_of_en_retard}{C.RESET}" if resultat.nb_of_en_retard else f"{C.GREEN}0{C.RESET}"
    bloc_c   = f"{C.RED}{len(bloquees)}{C.RESET}" if bloquees else f"{C.GREEN}0{C.RESET}"

    sep()
    print(f"  Makespan       {C.BOLD}{resultat.makespan_minutes//60}h {resultat.makespan_minutes%60:02d}min{C.RESET}")
    print(f"  Planifiées     {C.GREEN}{len(planif)}{C.RESET} / {len(resultat.taches)}")
    print(f"  Bloquées       {bloc_c}")
    print(f"  OF en retard   {retard_c}")
    if elapsed:
        print(f"  Temps calcul   {elapsed:.2f}s")
    print(f"  Stratégie      {C.DIM}{resultat.strategie_utilisee}{C.RESET}")
    if bloquees:
        print()
        for t in bloquees:
            print(f"    {C.RED}❌{C.RESET} {t.id}")
    sep()
    afficher_gantt(resultat, largeur=64, par="machine")


# ══════════════════════════════════════════════════════════════
# 1 — SOLVER HEURISTIQUE
# ══════════════════════════════════════════════════════════════

def test_heuristique():
    titre("1 · Solver Heuristique  (Priority Dispatching + Local Search)")
    parc = charger_parc()
    from solver.moteur import MoteurOrdonnancement
    print(f"\n  {len(parc.of_a_planifier())} OF à planifier — calcul en cours…")
    t0 = time.perf_counter()
    moteur   = MoteurOrdonnancement(parc, horizon_heures=168,
                                    nb_iterations_ls=200, timeout_sec=30)
    resultat = _silencieux(moteur.planifier)
    _afficher_resume(resultat, time.perf_counter() - t0)
    return resultat


# ══════════════════════════════════════════════════════════════
# 2 — SOLVER CP-SAT
# ══════════════════════════════════════════════════════════════

def test_cpsat():
    titre("2 · Solver CP-SAT  (Optimisation exacte OR-Tools)")
    from solver.cpsat.loader import ORTOOLS_AVAILABLE, BACKEND
    if ORTOOLS_AVAILABLE:
        ok(f"OR-Tools disponible — backend : {BACKEND}")
    else:
        warn("OR-Tools absent — stub Python (résultat non garanti optimal)")
        info("pip install ortools")
    parc = charger_parc()
    from solver.moteur_cpsat import MoteurOrdonnanCPSAT
    print(f"\n  {len(parc.of_a_planifier())} OF à planifier — calcul en cours…")
    t0 = time.perf_counter()
    moteur   = MoteurOrdonnanCPSAT(parc, horizon_heures=168, timeout_sec=60,
                                   nb_workers=4, log_solver=False,
                                   fallback_heuristique=True)
    resultat = _silencieux(moteur.planifier)
    _afficher_resume(resultat, time.perf_counter() - t0)
    return resultat


# ══════════════════════════════════════════════════════════════
# 3 — ALÉAS
# ══════════════════════════════════════════════════════════════

def test_aleas():
    titre("3 · Aléas  (panne machine → recalcul du planning)")
    from models.alea import SeveriteAlea
    from models.of import StatutOF
    from solver.moteur import MoteurOrdonnancement
    from solver.structures import StatutTache

    parc = charger_parc()

    # Choisir la première machine utilisée dans les OF
    machine_id = None
    for of in parc.of_a_planifier():
        gamme = parc.get_gamme(of.gamme_id)
        machine_id = gamme.operations[0].machines_compatibles[0]
        break
    if not machine_id:
        machine_id = list(parc.machines.keys())[0]

    # Planning initial
    print(f"\n  Planning initial (sans aléa)…")
    r0 = _silencieux(MoteurOrdonnancement(parc, horizon_heures=168,
                                         nb_iterations_ls=50).planifier)
    p0 = len([t for t in r0.taches if t.statut == StatutTache.PLANIFIEE])
    ok(f"Planning initial — {r0.makespan_minutes//60}h{r0.makespan_minutes%60:02d}min · {p0} tâches planifiées")

    # Déclarer panne
    duree = 180
    print(f"\n  {C.RED}🔴 Panne sur {machine_id} — {duree} min estimés{C.RESET}")
    alea, of_impactes = parc.declarer_panne(
        machine_id=machine_id, duree_estimee_min=duree,
        note="Test local", severite=SeveriteAlea.MODEREE,
    )
    ok(f"Aléa {alea.id} — retour estimé {alea.fin_estimee.strftime('%d/%m %H:%M')}")
    if of_impactes:
        warn(f"OF suspendus : {', '.join(of_impactes)}")

    # Remettre les OF suspendus
    from models.of import StatutOF
    for of in parc.ordres_fabrication.values():
        if of.statut == StatutOF.SUSPENDU:
            of.statut = StatutOF.CREE

    # Recalcul
    print(f"\n  Recalcul avec panne intégrée…")
    r1 = _silencieux(MoteurOrdonnancement(parc, horizon_heures=168,
                                         nb_iterations_ls=50).planifier)
    delta = r1.makespan_minutes - r0.makespan_minutes
    signe = f"+{delta}" if delta >= 0 else str(delta)
    col   = C.YELLOW if delta > 0 else C.GREEN
    ok(f"Recalcul — {r1.makespan_minutes//60}h{r1.makespan_minutes%60:02d}min  ({col}{signe} min{C.RESET})")

    _afficher_resume(r1, 0)

    sep()
    resolus = parc.resoudre_panne(machine_id=machine_id, notes="Réparé")
    ok(f"{machine_id} de nouveau disponible — {len(resolus)} aléa(s) clôturé(s)")
    return r1


# ══════════════════════════════════════════════════════════════
# 4 — AGENT ARIA
# ══════════════════════════════════════════════════════════════

def test_aria():
    titre("4 · Agent MIRA  (LLM conversationnel en terminal)")
    parc = charger_parc()

    from llm.agent import AgentPlanification
    from llm.client import detect_provider, DEFAULT_MODELS

    provider = detect_provider()
    if provider == "mock":
        warn("Aucune clé LLM — mode mock actif (détection par mots-clés)")
        info("export GROQ_API_KEY=gsk_...   ou   ANTHROPIC_API_KEY=sk-ant-...")
    else:
        ok(f"Provider : {provider.upper()} / {DEFAULT_MODELS.get(provider, '?')} ")

    agent = AgentPlanification(parc)

    # Smoke tests
    sep()
    print(f"  {C.DIM}Smoke tests…{C.RESET}")
    for msg in ["état du parc",
                f"panne {list(parc.machines.keys())[0]} 2h",
                f"{list(parc.machines.keys())[0]} est réparée",
                "lance le planning"]:
        r = _silencieux(agent.traiter, msg)
        col = C.GREEN if r.validation.valide else C.RED
        print(f"  {col}{'✅' if r.validation.valide else '❌'}{C.RESET} "
              f"{C.DIM}[{r.intention.value}]{C.RESET}  "
              f"{msg:<35}  {r.message_utilisateur[:55]}")

    # Mode interactif
    sep()
    print(f"\n  {C.BOLD}Chat interactif{C.RESET}  {C.DIM}(q pour quitter){C.RESET}")
    print(f"  {C.DIM}Exemples : état du parc · panne HELIO-A 3h · "
          f"lance le planning cpsat · pourquoi … ?{C.RESET}\n")

    while True:
        try:
            msg = input(f"  {C.CYAN}>{C.RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print(); break
        if not msg: continue
        if msg.lower() in ("q", "quit", "exit"): break

        r = _silencieux(agent.traiter, msg)
        col = C.GREEN if r.validation.valide else C.RED
        print(f"\n  {col}[{r.intention.value}]{C.RESET}  {r.message_utilisateur}")
        for w in r.validation.avertissements:
            print(f"  {C.YELLOW}⚠️  {w}{C.RESET}")
        for s in r.validation.suggestions:
            print(f"  {C.CYAN}💡 {s}{C.RESET}")
        for e in r.validation.erreurs:
            print(f"  {C.RED}❌ {e}{C.RESET}")

        if r.necessite_confirmation:
            print(f"  {C.YELLOW}❓ {r.message_confirmation}{C.RESET}")
            rep = input(f"  {C.CYAN}Confirmer ? (o/n) >{C.RESET} ").strip().lower()
            if rep in ("o", "oui", "y", "yes"):
                res = agent.executer(r, force=True)
                col2 = C.GREEN if res.get("succes") else C.RED
                print(f"  {col2}→ {res.get('message', '?')}{C.RESET}")
        elif r.est_executable():
            res = agent.executer(r)
            col2 = C.GREEN if res.get("succes") else C.RED
            print(f"  {col2}→ {res.get('message', '?')}{C.RESET}")
            if res.get("recommande_planning"):
                print(f"  {C.DIM}💡 Recalcul du planning recommandé{C.RESET}")
        print()


# ══════════════════════════════════════════════════════════════
# MENU
# ══════════════════════════════════════════════════════════════

SCENARIOS = {
    "1": ("Solver Heuristique",       test_heuristique),
    "2": ("Solver CP-SAT",            test_cpsat),
    "3": ("Aléas (panne → recalcul)", test_aleas),
    "4": ("Agent MIRA (interactif)",  test_aria),
}


def _run(choix):
    if choix in ("q", "quit"):
        return
    if choix == "all":
        for _, (_, fn) in SCENARIOS.items():
            try:   fn()
            except Exception as e:
                err(str(e)); import traceback; traceback.print_exc()
    elif choix in SCENARIOS:
        try:   SCENARIOS[choix][1]()
        except Exception as e:
            err(str(e)); import traceback; traceback.print_exc()
    else:
        err(f"Choix inconnu : {choix!r}  →  1 · 2 · 3 · 4 · all · q")


def menu():
    print(f"""
{C.BOLD}{C.BLUE}  ╔══════════════════════════════════════╗
  ║  APS — TEST LOCAL                   ║
  ║  {datetime.now().strftime('%d/%m/%Y %H:%M')}                      ║
  ╚══════════════════════════════════════╝{C.RESET}
""")
    for k, (label, _) in SCENARIOS.items():
        print(f"  {C.BOLD}[{k}]{C.RESET}  {label}")
    print(f"  {C.BOLD}[all]{C.RESET} Tout enchaîner")
    print(f"  {C.BOLD}[q]{C.RESET}   Quitter\n")
    try:
        _run(input(f"  {C.CYAN}Choix >{C.RESET} ").strip().lower())
    except (EOFError, KeyboardInterrupt):
        print()


if __name__ == "__main__":
    _run(sys.argv[1].lower()) if len(sys.argv) > 1 else menu()