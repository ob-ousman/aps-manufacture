"""
demo_reel_gantt.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Démo Gantt HTML — 10 machines, données en tableaux éditables.

Pour ajouter une machine  → éditer MACHINES_DEF
Pour ajouter une gamme   → éditer GAMMES_DEF
Pour ajouter un OF       → éditer OF_DEF
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from datetime import datetime, timedelta
from models import (
    Machine, SetupConfig, GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, NiveauUrgence, CalendrierProduction, TypeQuart,
    ParcIndustriel,
)
from solver import MoteurOrdonnancement, afficher_gantt
from solver.gantt import generer_gantt_html

NOW = datetime.now().replace(second=0, microsecond=0)


# ══════════════════════════════════════════════════════════════
# ① MACHINES  — modifier ici pour ajouter / retirer des machines
# ══════════════════════════════════════════════════════════════
# Chaque entrée : (id, nom, type_machine, vitesse_u_h, quarts, arret_inter_quart, setup_min)

MACHINES_DEF = [
    # ── Impression ────────────────────────────────────────────
    ("HELIO-A",    "Hélio AZJ-81050 A (8C)",  "impression_helio",      56_000, [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT], False, 90),
    ("HELIO-B",    "Hélio AZJ-81050 B (8C)",  "impression_helio",      53_200, [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT], False, 90),
    ("OFFSET-105", "RAPIDA 105 — 4C+vernis",  "impression_offset",    140_000, [TypeQuart.MATIN, TypeQuart.APREM],                False, 60),

    # ── Finition ──────────────────────────────────────────────
    ("DECOUPE-01", "Découpe YYMQJ-200/260",   "decoupe_emporte_piece", 20_000, [TypeQuart.MATIN, TypeQuart.APREM],                False, 45),
    ("GAUF-01",    "Gaufreuse YWJ-1000",       "gaufrage",              30_000, [TypeQuart.MATIN, TypeQuart.APREM],                False, 45),
    ("MAS-137A",   "Massicot 137 EM A",        "coupe",                600_000, [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT], False, 15),

    # ── Alimentation ──────────────────────────────────────────
    ("DEB-A",      "Débobineuse DZJ-800 A",   "debobinage",           500_000, [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT], False, 10),
    ("REFT-ZQ",    "Refendeuse ZQ-L1300B",    "refente",               24_000, [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT], False, 30),
    ("EXTRU-01",   "Extrusion OPTIMEX 60.30", "extrusion",             30_000, [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT], False, 120),

    # ── Manuel ────────────────────────────────────────────────
    ("TABLE-1",    "Table 1 — Opér. manuelles","operations_manuelles",  5_000, [TypeQuart.MATIN, TypeQuart.APREM],                True,   5),
]

# Vitesses spécifiques par produit (surcharge la vitesse par défaut)
# Format : {machine_id: {nom_produit: vitesse_u_h}}
VITESSES_PAR_PRODUIT = {
    "HELIO-A": {
        "ETI_BOISSON_HELIO":    56_000,
        "ETI_COSMETIQUE_HELIO": 42_000,
        "FILM_SNACK":           28_000,
        "FILM_LESSIVE":         22_000,
    },
    "HELIO-B": {
        "ETI_BOISSON_HELIO":    53_200,
        "ETI_COSMETIQUE_HELIO": 39_900,
        "FILM_SNACK":           26_600,
        "FILM_LESSIVE":         20_900,
    },
    "OFFSET-105": {
        "ETI_SUPERMONT_OFFSET": 140_000,
        "BOITE_PHARMA":          15_000,
    },
}

# Temps de changement entre produits pour certaines machines
# Format : {machine_id: {produit_from: {produit_to: duree_min}}}
SETUP_CHANGEMENTS = {
    "HELIO-A": {
        "ETI_BOISSON_HELIO":    {"ETI_COSMETIQUE_HELIO": 90, "FILM_SNACK": 120},
        "ETI_COSMETIQUE_HELIO": {"ETI_BOISSON_HELIO": 90,   "FILM_SNACK": 120},
    },
    "HELIO-B": {
        "ETI_BOISSON_HELIO":    {"ETI_COSMETIQUE_HELIO": 90},
    },
}


# ══════════════════════════════════════════════════════════════
# ② GAMMES  — séquence d'opérations par type de produit
# ══════════════════════════════════════════════════════════════
# Chaque opération : (numero, nom, type_op, [machines_compatibles], parallelisme)
# type_op : "usinage" | "controle" | "conditionnement" | "assemblage"

GAMMES_DEF = [
    {
        "id":      "GAM-ETI-HELIO",
        "produit": "ETI_HELIO",
        "ops": [
            (10, "Débobinage",      "usinage",          ["DEB-A"],                    False),
            (20, "Impression Hélio","usinage",           ["HELIO-A", "HELIO-B"],       True),
            (30, "Découpe",         "usinage",           ["DECOUPE-01"],               False),
            (40, "Tri & emballage", "conditionnement",   ["TABLE-1"],                  False),
        ],
    },
    {
        "id":      "GAM-ETI-GAUF",
        "produit": "ETI_GAUFREE",
        "ops": [
            (10, "Débobinage",      "usinage",           ["DEB-A"],                   False),
            (20, "Impression Hélio","usinage",            ["HELIO-A", "HELIO-B"],      True),
            (30, "Gaufrage",        "usinage",            ["GAUF-01"],                 False),
            (40, "Découpe",         "usinage",            ["DECOUPE-01"],              False),
            (50, "Tri & emballage", "conditionnement",    ["TABLE-1"],                 False),
        ],
    },
    {
        "id":      "GAM-OFFSET-ETI",
        "produit": "ETI_OFFSET",
        "ops": [
            (10, "Impression Offset","usinage",           ["OFFSET-105"],              False),
            (20, "Coupe massicot",   "usinage",           ["MAS-137A"],                False),
            (30, "Tri & emballage",  "conditionnement",   ["TABLE-1"],                 False),
        ],
    },
    {
        "id":      "GAM-FLEX",
        "produit": "FILM_EMBALLAGE",
        "ops": [
            (10, "Extrusion",       "usinage",            ["EXTRU-01"],               False),
            (20, "Hélio",           "usinage",            ["HELIO-A", "HELIO-B"],      True),
            (30, "Refente",         "usinage",            ["REFT-ZQ"],                False),
            (40, "Conditionnement", "conditionnement",    ["TABLE-1"],                False),
        ],
    },
]


# ══════════════════════════════════════════════════════════════
# ③ ORDRES DE FABRICATION  — ajouter / modifier ici
# ══════════════════════════════════════════════════════════════
# Chaque OF :
#   id, produit, gamme_id, quantite, taille_lot, urgence,
#   delai_lancement_h (depuis NOW), delai_fin_h (depuis NOW),
#   client, ref_commande, parallelisme_force, notes

OF_DEF = [
    # id               produit                 gamme            qté      lot    urgence                  lanc  fin   client                  ref             para   notes
    ("OF-H001", "ETI_BOISSON_HELIO",    "GAM-ETI-HELIO",  500_000, 250_000, NiveauUrgence.URGENT,       0,   48,  "BRASSERIE NATIONALE",  "CMD-H001",     True,  "Étiquette bière 150mm"),
    ("OF-H002", "ETI_BOISSON_HELIO",    "GAM-ETI-HELIO",  300_000, 150_000, NiveauUrgence.NORMAL,       6,   96,  "BRASSERIE NATIONALE",  "CMD-H002",     False, ""),
    ("OF-HG001","ETI_COSMETIQUE_HELIO", "GAM-ETI-GAUF",   200_000, 100_000, NiveauUrgence.ELEVE,        2,   72,  "COSMET SARL",          "CMD-HG001",    False, "Étiquette gaufrée 200mm"),
    ("OF-F001", "FILM_SNACK",           "GAM-FLEX",        80_000,  40_000, NiveauUrgence.CRITIQUE,      0,   48,  "SNACK INDUSTRIE",      "CMD-F001",     True,  "Ligne client arrêtée"),
    ("OF-O001", "ETI_SUPERMONT_OFFSET", "GAM-OFFSET-ETI", 500_000, 250_000, NiveauUrgence.ELEVE,        4,   96,  "S.A. SOURCE DU PAYS",  "CMD-O001",     True,  ""),
    ("OF-OB001","ETI_SUPERMONT_OFFSET", "GAM-OFFSET-ETI", 100_000,  50_000, NiveauUrgence.ELEVE,        3,   72,  "PHARMA PLUS",          "CMD-OB001",    False, ""),
]


# ══════════════════════════════════════════════════════════════
# ④ CALENDRIER  — modifier ici les quarts et la durée
# ══════════════════════════════════════════════════════════════

CAL_JOURS   = 30                              # durée du calendrier
CAL_QUARTS  = [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT]  # quarts actifs


# ══════════════════════════════════════════════════════════════
# ⑤ PARAMÈTRES SOLVER  — horizon et comportement
# ══════════════════════════════════════════════════════════════

HORIZON_HEURES    = 0      # 0 = calculé automatiquement depuis la charge
MARGE_HORIZON     = 1.8    # multiplicateur de sécurité pour l'horizon auto
ITERATIONS_LS     = 500    # local search iterations (heuristique)
TIMEOUT_SEC       = 30     # timeout solver
GANTT_HTML_OUTPUT = "gantt_reel.html"   # fichier Gantt HTML généré
GANTT_HTML_TITRE  = "Planning Imprimerie — 10 machines"


# ══════════════════════════════════════════════════════════════
# CONSTRUCTION (ne pas modifier sauf cas avancé)
# ══════════════════════════════════════════════════════════════

TYPE_OP_MAP = {
    "usinage":          TypeOperation.USINAGE,
    "controle":         TypeOperation.CONTROLE,
    "conditionnement":  TypeOperation.CONDITIONNEMENT,
    "assemblage":       TypeOperation.ASSEMBLAGE,
}

def construire_parc() -> ParcIndustriel:
    parc = ParcIndustriel(nom="Imprimerie & Emballage — 10 machines")

    # ── Machines ──────────────────────────────────────────────
    for mid, nom, mtype, vitesse, quarts, arret, setup_min in MACHINES_DEF:
        changements = SETUP_CHANGEMENTS.get(mid, {})
        parc.ajouter_machine(Machine(
            id=mid, nom=nom, type_machine=mtype,
            vitesse_production=vitesse,
            vitesse_par_produit=VITESSES_PAR_PRODUIT.get(mid, {}),
            arret_inter_quart=arret,
            quarts_autorises=quarts,
            setup=SetupConfig(temps_defaut_min=setup_min,
                              matrice_changement=changements),
        ))

    # ── Gammes ────────────────────────────────────────────────
    for gdef in GAMMES_DEF:
        ops = [
            Operation(num, nom, TYPE_OP_MAP[ttype], machines, para)
            for num, nom, ttype, machines, para in gdef["ops"]
        ]
        parc.ajouter_gamme(GammeOperatoire(
            id=gdef["id"], nom_produit=gdef["produit"], operations=ops,
        ))

    # ── Calendrier ────────────────────────────────────────────
    parc.calendrier = CalendrierProduction(
        date_debut=NOW.date(),
        date_fin=(NOW + timedelta(days=CAL_JOURS)).date(),
        quarts_actifs=CAL_QUARTS,
    )
    return parc


def creer_ofs(parc: ParcIndustriel):
    for (oid, produit, gamme_id, qte, lot, urgence,
         lanc_h, fin_h, client, ref, para, notes) in OF_DEF:
        parc.ajouter_of(OrdreFabrication(
            id=oid, nom_produit=produit, gamme_id=gamme_id,
            quantite_cible=qte, taille_lot=lot,
            urgence=urgence,
            date_lancement_souhaitee=NOW + timedelta(hours=lanc_h),
            date_fin_souhaitee=NOW + timedelta(hours=fin_h),
            client=client, reference_commande=ref,
            parallelisme_force=para, notes=notes,
        ))


def calculer_horizon_auto(parc: ParcIndustriel, marge: float) -> int:
    import math
    charge: dict[str, float] = {}
    for of in parc.of_a_planifier():
        gamme = parc.get_gamme(of.gamme_id)
        if not gamme: continue
        for op in gamme.operations:
            if not op.machines_compatibles: continue
            m = parc.get_machine(op.machines_compatibles[0])
            if not m: continue
            vit = m.vitesse_par_produit.get(of.nom_produit, m.vitesse_production) or 1
            charge[m.type_machine] = charge.get(m.type_machine, 0) + of.quantite_cible / vit
    nb = {}
    for m in parc.machines.values():
        nb[m.type_machine] = nb.get(m.type_machine, 0) + 1
    if not charge:
        return 168
    max_eff = max(ch / nb.get(mt, 1) for mt, ch in charge.items())
    h = max(72, math.ceil(max_eff * marge) + 48)
    goulot = max(charge, key=lambda mt: charge[mt] / nb.get(mt, 1))
    print(f"  📐 Horizon auto : {h}h ({h//24}j {h%24}h) — goulot : {goulot}")
    return h


# ══════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import traceback

    print(f"\n{'━'*60}")
    print(f"  🏭 {GANTT_HTML_TITRE}")
    print(f"{'━'*60}")

    # ── Résumé de la configuration ────────────────────────────
    print(f"\n  {'Machines':10} : {len(MACHINES_DEF)}")
    for mid, nom, mtype, vit, quarts, _, setup in MACHINES_DEF:
        q = "+".join(q.value[:3] for q in quarts)
        print(f"    {mid:<12} {mtype:<25} {vit:>8,} u/h  quarts:[{q}]  setup:{setup}min")

    print(f"\n  {'Gammes':10} : {len(GAMMES_DEF)}")
    for g in GAMMES_DEF:
        ops_str = " → ".join(o[1] for o in g["ops"])
        print(f"    {g['id']:<18} {ops_str}")

    print(f"\n  {'OF':10} : {len(OF_DEF)}")
    print(f"  {'ID':<10} {'Produit':<25} {'Qté':>9} {'Lot':>9} {'Urgence':<10} {'Délai fin':>10}  Client")
    print(f"  {'─'*85}")
    for oid, produit, _, qte, lot, urgence, _, fin_h, client, *_ in OF_DEF:
        deadline = NOW + timedelta(hours=fin_h)
        print(f"  {oid:<10} {produit:<25} {qte:>9,} {lot:>9,} {urgence.name:<10} "
              f"{deadline.strftime('%d/%m %H:%M'):>10}  {client}")

    # ── Construire parc + OF ──────────────────────────────────
    parc = construire_parc()
    creer_ofs(parc)

    # ── Horizon ───────────────────────────────────────────────
    h = HORIZON_HEURES if HORIZON_HEURES > 0 else calculer_horizon_auto(parc, MARGE_HORIZON)

    # ── Solver ───────────────────────────────────────────────
    print(f"\n  ⚙️  Calcul du planning (horizon={h}h)...")
    try:
        moteur  = MoteurOrdonnancement(parc, horizon_heures=h, timeout_sec=TIMEOUT_SEC,
                                       nb_iterations_ls=ITERATIONS_LS)
        resultat = moteur.planifier()
    except Exception as e:
        print(f"\n  ❌ Erreur solver : {e}")
        traceback.print_exc()
        exit(1)

    # ── Résultat terminal ─────────────────────────────────────
    resultat.afficher_resume()
    afficher_gantt(resultat, largeur=80, par="machine")

    # ── Générer le Gantt HTML ─────────────────────────────────
    print(f"\n  📊 Génération du Gantt HTML...")
    path = generer_gantt_html(
        resultat, parc,
        fichier_sortie=GANTT_HTML_OUTPUT,
        titre=GANTT_HTML_TITRE,
    )
    print(f"  ✅ Ouvre dans ton navigateur : {path}")