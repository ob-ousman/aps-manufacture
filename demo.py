"""
demo.py — Démonstration complète du modèle de données.

Simule un atelier avec :
  - 4 machines (2 fraiseuses CNC, 1 tour CN, 1 table contrôle)
  - 2 gammes opératoires (pièce mécanique A et B)
  - 3 OF dont 1 urgent
  - 1 simulation de panne
"""

from datetime import datetime, timedelta, date
from models import (
    Machine, SetupConfig, StatutMachine,
    GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, StatutOF, NiveauUrgence,
    CalendrierProduction, TypeQuart,
    ParcIndustriel
)


def separator(titre: str):
    print(f"\n{'═'*60}")
    print(f"  {titre}")
    print('═'*60)


# ─────────────────────────────────────────────────────────────
# 1. CRÉATION DU PARC
# ─────────────────────────────────────────────────────────────
separator("1. CRÉATION DU PARC INDUSTRIEL")

parc = ParcIndustriel(nom="Atelier Mécanique Précision")

# ─── Machines ────────────────────────────────────────────────

# Setup : changement de produit sur fraiseuses
setup_fraiseuse = SetupConfig(
    temps_defaut_min=30,
    matrice_changement={
        "PIECE_A": {"PIECE_B": 45, "PIECE_C": 20},
        "PIECE_B": {"PIECE_A": 45, "PIECE_C": 35},
    }
)

fraiseuse_1 = Machine(
    id="FR-01",
    nom="Fraiseuse CNC #1",
    type_machine="fraiseuse_cnc",
    vitesse_production=12.0,          # 12 pièces/heure
    arret_inter_quart=True,           # S'arrête entre les quarts
    quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM],
    setup=setup_fraiseuse,
    description="Fraiseuse 5 axes haute précision"
)

fraiseuse_2 = Machine(
    id="FR-02",
    nom="Fraiseuse CNC #2",
    type_machine="fraiseuse_cnc",
    vitesse_production=10.0,          # Légèrement moins rapide
    arret_inter_quart=True,
    quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT],
    setup=setup_fraiseuse,
    description="Fraiseuse 3 axes polyvalente"
)

tour_cn = Machine(
    id="TO-01",
    nom="Tour CN",
    type_machine="tour_cn",
    vitesse_production=18.0,
    arret_inter_quart=False,          # Tourne en continu 24h/24
    quarts_autorises=list(TypeQuart),
    setup=SetupConfig(temps_defaut_min=15),
    description="Tour numérique bi-broche"
)

table_controle = Machine(
    id="CT-01",
    nom="Table de Contrôle",
    type_machine="controle",
    vitesse_production=30.0,          # Rapide : vérification 30 pièces/h
    arret_inter_quart=True,
    quarts_autorises=[TypeQuart.MATIN, TypeQuart.APREM],
    setup=SetupConfig(temps_defaut_min=5),
    description="Métrologie tridimensionnelle"
)

for machine in [fraiseuse_1, fraiseuse_2, tour_cn, table_controle]:
    parc.ajouter_machine(machine)
    print(f"  ✅ {machine}")


# ─────────────────────────────────────────────────────────────
# 2. GAMMES OPÉRATOIRES
# ─────────────────────────────────────────────────────────────
separator("2. DÉFINITION DES GAMMES OPÉRATOIRES")

# Gamme Pièce A : Fraisage → Tournage → Contrôle
gamme_A = GammeOperatoire(
    id="GAM-PIECE-A",
    nom_produit="PIECE_A",
    version="v2",
    operations=[
        Operation(
            numero=10,
            nom="Fraisage ébauche",
            type_op=TypeOperation.USINAGE,
            machines_compatibles=["FR-01", "FR-02"],
            parallelisme_autorise=True,   # Production en // autorisée en urgence
            description="Surfaçage + dégagement matière"
        ),
        Operation(
            numero=20,
            nom="Tournage finition",
            type_op=TypeOperation.USINAGE,
            machines_compatibles=["TO-01"],
            overlap_precedent=0.0,        # Doit attendre fin OP10
            description="Tournage des alésages"
        ),
        Operation(
            numero=30,
            nom="Contrôle dimensionnel",
            type_op=TypeOperation.CONTROLE,
            machines_compatibles=["CT-01"],
            bloquante=True,
            description="Vérification tolérances ISO"
        ),
    ]
)

# Gamme Pièce B : Fraisage direct → Contrôle (gamme courte)
gamme_B = GammeOperatoire(
    id="GAM-PIECE-B",
    nom_produit="PIECE_B",
    version="v1",
    operations=[
        Operation(
            numero=10,
            nom="Fraisage complet",
            type_op=TypeOperation.USINAGE,
            machines_compatibles=["FR-01", "FR-02"],
            parallelisme_autorise=True,
        ),
        Operation(
            numero=20,
            nom="Contrôle visuel",
            type_op=TypeOperation.CONTROLE,
            machines_compatibles=["CT-01"],
        ),
    ]
)

for gamme in [gamme_A, gamme_B]:
    parc.ajouter_gamme(gamme)
    print(f"  ✅ {gamme}")
    for op in gamme.operations:
        print(f"      → {op}")


# ─────────────────────────────────────────────────────────────
# 3. ORDRES DE FABRICATION
# ─────────────────────────────────────────────────────────────
separator("3. CRÉATION DES ORDRES DE FABRICATION")

maintenant = datetime.now()

# OF normal — livraison dans 5 jours
of_001 = OrdreFabrication(
    id="OF-2026-001",
    nom_produit="PIECE_A",
    gamme_id="GAM-PIECE-A",
    quantite_cible=240,
    taille_lot=60,
    unite="pièce",
    urgence=NiveauUrgence.NORMAL,
    date_lancement_souhaitee=maintenant + timedelta(hours=2),
    date_fin_souhaitee=maintenant + timedelta(days=5),
    client="Renault SAS",
    reference_commande="CMD-44512"
)

# OF urgent — livraison dans 24h
of_002 = OrdreFabrication(
    id="OF-2026-002",
    nom_produit="PIECE_B",
    gamme_id="GAM-PIECE-B",
    quantite_cible=80,
    taille_lot=40,
    unite="pièce",
    urgence=NiveauUrgence.URGENT,
    date_lancement_souhaitee=maintenant,
    date_fin_souhaitee=maintenant + timedelta(hours=24),
    client="Airbus",
    reference_commande="CMD-AIR-9901",
    parallelisme_force=True          # Forcer les 2 fraiseuses en parallèle
)

# OF critique — ligne client à l'arrêt
of_003 = OrdreFabrication(
    id="OF-2026-003",
    nom_produit="PIECE_A",
    gamme_id="GAM-PIECE-A",
    quantite_cible=50,
    taille_lot=50,
    unite="pièce",
    urgence=NiveauUrgence.CRITIQUE,
    date_lancement_souhaitee=maintenant,
    date_fin_souhaitee=maintenant + timedelta(hours=8),
    client="PSA Groupe",
    reference_commande="CMD-PSA-ARRET",
    machines_forcees={10: "FR-01"},  # OP10 forcée sur FR-01
    notes="Ligne de montage client à l'arrêt. Livraison impérative avant 18h."
)

for of in [of_001, of_002, of_003]:
    warnings = parc.ajouter_of(of)
    print(f"\n  ✅ {of}")
    print(f"     Poids priorité  : {of.poids_priorite}")
    print(f"     Nombre de lots  : {of.nb_lots} × {of.taille_lot} {of.unite}")
    if warnings:
        for w in warnings:
            print(f"     {w}")


# ─────────────────────────────────────────────────────────────
# 4. CALENDRIER & QUARTS
# ─────────────────────────────────────────────────────────────
separator("4. CALENDRIER DE PRODUCTION")

calendrier = CalendrierProduction(
    date_debut=maintenant.date(),
    date_fin=(maintenant + timedelta(days=3)).date(),
    quarts_actifs=[TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT]
)
parc.calendrier = calendrier

quarts = calendrier.generer_quarts()
print(f"\n  Quarts générés sur 3 jours : {len(quarts)}")
for q in quarts[:6]:  # Affiche les 6 premiers
    print(f"  {q}  ({q.duree_minutes} min)")
print("  ...")


# ─────────────────────────────────────────────────────────────
# 5. FILE DE PRIORITÉ (input pour le solver)
# ─────────────────────────────────────────────────────────────
separator("5. FILE D'ORDONNANCEMENT (par priorité)")

of_tries = parc.of_a_planifier()
for rang, of in enumerate(of_tries, 1):
    retard_flag = "🔴 EN RETARD" if of.en_retard else ""
    print(f"  #{rang}  {of.id:<20} "
          f"urgence={of.urgence.name:<9} "
          f"poids={of.poids_priorite:<6} "
          f"client={of.client:<15} {retard_flag}")


# ─────────────────────────────────────────────────────────────
# 6. SIMULATION D'UNE PANNE
# ─────────────────────────────────────────────────────────────
separator("6. SIMULATION ALÉA — PANNE MACHINE FR-01")

# Mettre l'OF critique en cours d'abord
of_003.demarrer()
print(f"\n  Avant panne : {of_003.id} → {of_003.statut.value}")

of_impactes = parc.declarer_panne("FR-01", note="Broche cassée")
print(f"\n  🔧 Panne déclarée sur FR-01")
print(f"  OF impactés et suspendus : {of_impactes}")
print(f"  Après panne  : {of_003.id} → {of_003.statut.value}")
print(f"  Notes OF     : {of_003.notes.strip()}")
print(f"\n  ⚡ Le solver doit être relancé pour replanifier ces {len(of_impactes)} OF.")


# ─────────────────────────────────────────────────────────────
# 7. ÉTAT GLOBAL DU PARC
# ─────────────────────────────────────────────────────────────
separator("7. TABLEAU DE BORD — ÉTAT DU PARC")

etat = parc.etat_parc()
print(f"\n  {parc}")
print(f"\n  Machines :")
for statut, nb in etat["machines_par_statut"].items():
    print(f"    {statut:<20} : {nb}")
print(f"\n  Ordres de Fabrication :")
for statut, nb in etat["of_par_statut"].items():
    print(f"    {statut:<20} : {nb}")
print(f"\n  OF urgents     : {etat['nb_of_urgents']}")
print(f"  OF en retard   : {etat['nb_of_en_retard']}")

separator("✅ MODÈLE DE DONNÉES — VALIDATION COMPLÈTE")
print("\n  Tous les modèles sont fonctionnels.")
print("  Prochaine étape : Moteur CP-SAT (ordonnancement par contraintes)\n")
