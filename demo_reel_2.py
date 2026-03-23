"""
demo_reel2.py — Parc industriel réel : imprimerie/emballage complet
Version robuste avec :
  • Calcul automatique de l'horizon nécessaire
  • Détection d'infaisabilité gracieuse (jamais de crash)
  • Diagnostic LLM-ready ultra-verbeux
  • Recommandations d'optimisation automatiques
"""

import math, traceback
from datetime import datetime, timedelta
from models import (
    Machine, SetupConfig, GammeOperatoire, Operation, TypeOperation,
    OrdreFabrication, NiveauUrgence, CalendrierProduction, TypeQuart,
    ParcIndustriel, SeveriteAlea,
)
from solver import MoteurOrdonnancement, MoteurOrdonnanCPSAT, afficher_gantt

MAINTENANT = datetime.now().replace(second=0, microsecond=0)

def sep(titre, car="━", largeur=72):
    print(f"\n{car*largeur}\n  {titre}\n{car*largeur}")

def info(msg):  print(f"  ℹ️  {msg}")
def ok(msg):    print(f"  ✅ {msg}")
def warn(msg):  print(f"  ⚠️  {msg}")
def err(msg):   print(f"  ❌ {msg}")
def rec(msg):   print(f"  💡 {msg}")

CADENCES_HELIO = {
    "ETI_BOISSON_HELIO": 56_000, "ETI_COSMETIQUE_HELIO": 42_000,
    "FILM_SNACK": 28_000, "FILM_LESSIVE": 22_000,
}
CADENCES_OFFSET_105 = {
    "ETI_SUPERMONT_OFFSET": 140_000, "ETI_NGOK_OFFSET": 117_000,
    "BOITE_COSMETIQUE": 26_000, "BOITE_PHARMA": 15_000,
}
CADENCES_OFFSET_104 = {k: int(v*0.87) for k,v in CADENCES_OFFSET_105.items()}


# ══════════════════════════════════════════════════════════════════
# ESTIMATION AUTOMATIQUE DE L'HORIZON
# ══════════════════════════════════════════════════════════════════

def estimer_horizon_necessaire(parc, marge=1.8):
    charge = {}
    for of in parc.of_a_planifier():
        gamme = parc.get_gamme(of.gamme_id)
        if not gamme:
            continue
        for op in gamme.operations:
            if not op.machines_compatibles:
                continue
            m = parc.get_machine(op.machines_compatibles[0])
            if not m:
                continue
            vit = m.vitesse_par_produit.get(of.nom_produit, m.vitesse_production) or 1
            charge[m.type_machine] = charge.get(m.type_machine, 0) + of.quantite_cible / vit

    nb = {m.type_machine: 0 for m in parc.machines.values()}
    for m in parc.machines.values():
        nb[m.type_machine] += 1

    print(f"\n  {'Type machine':<30} {'Charge (h)':>10}  {'Machines':>8}  {'Eff. (h)':>10}")
    print(f"  {'─'*65}")
    max_eff, goulot = 0, ""
    for mtype, ch in sorted(charge.items(), key=lambda x: -x[1]):
        n = nb.get(mtype, 1)
        eff = ch / n
        sym = " ← GOULOT" if eff == max(charge[t]/nb.get(t,1) for t in charge) else ""
        print(f"  {mtype:<30} {ch:>10.1f}  {n:>8}  {eff:>10.1f}{sym}")
        if eff > max_eff:
            max_eff = eff
            goulot = mtype

    horizon = math.ceil(max_eff * marge) + 48
    horizon = max(horizon, 72)
    print(f"\n  Goulot : {goulot} → horizon calculé : {horizon}h ({horizon//24}j {horizon%24}h) [×{marge}]")
    return horizon


# ══════════════════════════════════════════════════════════════════
# DIAGNOSTIC LLM-READY
# ══════════════════════════════════════════════════════════════════

def diagnostiquer_planning(parc, resultat, nom_solver):
    diag = {
        "solver": nom_solver, "faisable": resultat is not None,
        "makespan_h": 0, "of_total": len(parc.of_a_planifier()),
        "of_en_retard": 0, "of_non_planifies": [], "retard_total_h": 0,
        "goulots": [], "machines_sous_utilisees": [],
        "details_of": [], "recommandations": [], "alertes_critiques": [],
    }
    if resultat is None:
        diag["alertes_critiques"].append(
            "PLANNING INFAISABLE : solver sans solution. "
            "Vérifier gammes, machines disponibles et quarts autorisés."
        )
        return diag

    diag["makespan_h"] = round(resultat.makespan_minutes / 60, 1)
    diag["of_en_retard"] = resultat.nb_of_en_retard
    diag["retard_total_h"] = round(resultat.retard_total_minutes / 60, 1)

    non_plan = [t for t in resultat.taches if t.debut_planifie is None]
    if non_plan:
        oids = list(set(t.of_id for t in non_plan))
        diag["of_non_planifies"] = oids
        diag["alertes_critiques"].append(
            f"{len(non_plan)} tâches non planifiées sur {len(oids)} OF : "
            f"{', '.join(oids)}. Cause probable : horizon trop court."
        )

    for of_id in list(dict.fromkeys(t.of_id for t in resultat.taches)):
        of_obj = parc.get_of(of_id)
        taches = [t for t in resultat.taches if t.of_id == of_id and t.debut_planifie]
        if not taches:
            diag["details_of"].append({"of_id": of_id, "statut": "NON_PLANIFIE",
                "cause": "Aucune tâche planifiée"})
            continue
        debut = min(t.debut_planifie for t in taches)
        fin   = max(t.fin_planifiee for t in taches if t.fin_planifiee)
        en_retard = of_obj.date_fin_souhaitee and fin > of_obj.date_fin_souhaitee
        retard_min = int((fin - of_obj.date_fin_souhaitee).total_seconds()/60) if en_retard else 0
        machines = list(set(t.machine_assignee for t in taches if t.machine_assignee))
        d = {
            "of_id": of_id, "produit": of_obj.nom_produit,
            "client": getattr(of_obj, "client", "—"),
            "quantite": of_obj.quantite_cible, "urgence": of_obj.urgence.name,
            "statut": "EN_RETARD" if en_retard else "OK",
            "debut_planifie": debut.strftime("%d/%m/%Y %H:%M"),
            "fin_planifiee": fin.strftime("%d/%m/%Y %H:%M"),
            "deadline": of_obj.date_fin_souhaitee.strftime("%d/%m/%Y %H:%M") if of_obj.date_fin_souhaitee else "—",
            "retard_minutes": retard_min,
            "duree_totale_h": round((fin-debut).total_seconds()/3600, 1),
            "machines_utilisees": machines, "nb_taches": len(taches),
        }
        if en_retard:
            causes = []
            surcharges = [mid for mid,tx in resultat.taux_utilisation_machines.items() if tx>=75]
            if any(mid in machines for mid in surcharges):
                causes.append(f"machine(s) saturée(s) : {[m for m in machines if m in surcharges]}")
            of_prio = [o for o in parc.of_a_planifier() if o.id!=of_id and o.poids_priorite>of_obj.poids_priorite]
            if of_prio:
                causes.append(f"préemption par {len(of_prio)} OF prioritaires")
            if of_obj.nb_lots < 2:
                causes.append("lot unique non parallélisable")
            d["cause_retard"] = " | ".join(causes) if causes else "capacité insuffisante"
        diag["details_of"].append(d)

    for mid, taux in sorted(resultat.taux_utilisation_machines.items(), key=lambda x:-x[1]):
        m = parc.machines.get(mid)
        if not m: continue
        if taux >= 75:
            diag["goulots"].append({"machine_id": mid, "type": m.type_machine,
                "taux": taux, "impact": "CRITIQUE" if taux>=90 else "ÉLEVÉ"})
        elif 0 < taux < 20:
            diag["machines_sous_utilisees"].append({"machine_id": mid,
                "type": m.type_machine, "taux": taux})

    # Recommandations
    recs = []
    for g in diag["goulots"]:
        nb_type = sum(1 for m in parc.machines.values() if m.type_machine==g["type"])
        recs.append(
            f"{'[URGENT] ' if g['impact']=='CRITIQUE' else ''}{g['machine_id']} "
            f"({g['type']}) saturé à {g['taux']:.0f}%. {nb_type} machine(s) de ce type. "
            f"→ Ajouter une machine ou activer le quart de nuit."
        )
    for d in sorted([x for x in diag["details_of"] if x.get("statut")=="EN_RETARD"],
                    key=lambda x:-x["retard_minutes"])[:3]:
        h, m2 = d["retard_minutes"]//60, d["retard_minutes"]%60
        of_obj = parc.get_of(d["of_id"])
        lot_conseille = (of_obj.taille_lot or of_obj.quantite_cible) // 2
        recs.append(
            f"OF {d['of_id']} ({d['urgence']}) retard {h}h{m2:02d}m. "
            f"Cause : {d.get('cause_retard','?')}. "
            f"→ Passer CRITIQUE + parallelisme_force=True + taille_lot={lot_conseille:,}"
        )
    if diag["of_non_planifies"]:
        recs.append(
            f"OF non planifiés : {', '.join(diag['of_non_planifies'])}. "
            f"→ Augmenter horizon_heures ou réduire les quantités."
        )
    machines_sans_nuit = [
        m.id for m in parc.machines.values()
        if TypeQuart.NUIT not in m.quarts_autorises
        and resultat.taux_utilisation_machines.get(m.id, 0) > 50
    ]
    if machines_sans_nuit:
        recs.append(
            f"Machines chargées sans quart de nuit : {', '.join(machines_sans_nuit[:4])}. "
            f"→ Activer TypeQuart.NUIT = +8h/jour de capacité."
        )
    diag["recommandations"] = recs
    return diag


def afficher_diagnostic(diag):
    sep(f"DIAGNOSTIC — {diag['solver']}", car="─")
    if not diag["faisable"]:
        for a in diag["alertes_critiques"]: err(a)
        return

    print(f"\n  {'KPI':<40} {'Valeur':>12}")
    print(f"  {'─'*54}")
    print(f"  {'Makespan total':<40} {diag['makespan_h']:>10.1f}h")
    print(f"  {'OF planifiés OK':<40} {diag['of_total']-diag['of_en_retard']-len(diag['of_non_planifies']):>12}")
    print(f"  {'OF en retard':<40} {diag['of_en_retard']:>12}")
    print(f"  {'OF non planifiés':<40} {len(diag['of_non_planifies']):>12}")
    print(f"  {'Retard cumulé':<40} {diag['retard_total_h']:>10.1f}h")

    if diag["alertes_critiques"]:
        print(f"\n  🚨 ALERTES :")
        for a in diag["alertes_critiques"]: err(a)

    print(f"\n  📋 PLANNING PAR OF :")
    print(f"  {'OF':<10} {'Produit':<22} {'Début':>14}  {'Fin':>14}  "
          f"{'Statut':>12}  {'Retard':>8}  {'Machines'}")
    print(f"  {'─'*105}")
    for d in diag["details_of"]:
        sym = "✅ OK" if d.get("statut")=="OK" else ("❌ RETARD" if d.get("statut")=="EN_RETARD" else "⛔ N/A")
        ret = f"+{d.get('retard_minutes',0)//60}h{d.get('retard_minutes',0)%60:02d}m" if d.get("retard_minutes") else "—"
        mach = ", ".join(d.get("machines_utilisees",[]))[:28]
        print(f"  {d['of_id']:<10} {d.get('produit','—'):<22} "
              f"{d.get('debut_planifie','—'):>14}  {d.get('fin_planifiee','—'):>14}  "
              f"{sym:>12}  {ret:>8}  {mach}")
        if d.get("cause_retard"):
            warn(f"    ↳ Cause [{d['of_id']}] : {d['cause_retard']}")
            warn(f"      Deadline : {d.get('deadline','—')}  |  Durée planifiée : {d.get('duree_totale_h','?')}h")

    if diag["goulots"]:
        print(f"\n  🔴 GOULOTS (utilisation ≥ 75%) :")
        for g in diag["goulots"]:
            sym = "🔴" if g["impact"]=="CRITIQUE" else "🟡"
            print(f"  {sym} {g['machine_id']:<14} {g['type']:<30} {g['taux']:>5.1f}%  [{g['impact']}]")

    if diag["machines_sous_utilisees"]:
        print(f"\n  🔵 SOUS-UTILISÉES (< 20%) :")
        for s in diag["machines_sous_utilisees"]:
            print(f"     {s['machine_id']:<14} {s['type']:<30} {s['taux']:>5.1f}%")

    if diag["recommandations"]:
        print(f"\n  💡 RECOMMANDATIONS ({len(diag['recommandations'])}) :")
        for i, r in enumerate(diag["recommandations"], 1):
            print(f"\n  [{i}] {r}")


def planifier_resilient(moteur_class, parc, horizon_h, timeout, **kw):
    try:
        return moteur_class(parc, horizon_heures=horizon_h, timeout_sec=timeout, **kw).planifier(), None
    except Exception as e:
        return None, (str(e), traceback.format_exc())


# ══════════════════════════════════════════════════════════════════
# CONSTRUCTION PARC
# ══════════════════════════════════════════════════════════════════

def construire_parc(horizon_jours=90):
    parc = ParcIndustriel(nom="Imprimerie & Emballage — Parc Complet")
    sh = SetupConfig(temps_defaut_min=90, matrice_changement={
        "ETI_BOISSON_HELIO":    {"ETI_COSMETIQUE_HELIO":90,"FILM_SNACK":120,"FILM_LESSIVE":120},
        "ETI_COSMETIQUE_HELIO": {"ETI_BOISSON_HELIO":90,"FILM_SNACK":120,"FILM_LESSIVE":120},
        "FILM_SNACK":           {"ETI_BOISSON_HELIO":120,"FILM_LESSIVE":60},
        "FILM_LESSIVE":         {"ETI_BOISSON_HELIO":120,"FILM_SNACK":60},
    })
    so = SetupConfig(temps_defaut_min=60, matrice_changement={
        "ETI_SUPERMONT_OFFSET": {"ETI_NGOK_OFFSET":45,"BOITE_COSMETIQUE":90,"BOITE_PHARMA":90},
        "ETI_NGOK_OFFSET":      {"ETI_SUPERMONT_OFFSET":45,"BOITE_COSMETIQUE":90},
        "BOITE_COSMETIQUE":     {"ETI_SUPERMONT_OFFSET":90,"BOITE_PHARMA":60},
        "BOITE_PHARMA":         {"ETI_SUPERMONT_OFFSET":90,"BOITE_COSMETIQUE":60},
    })
    for mid, nom, c in [("HELIO-A","Hélio A (8C)",1.0),("HELIO-B","Hélio B (8C)",0.95)]:
        parc.ajouter_machine(Machine(id=mid,nom=nom,type_machine="impression_helio",
            vitesse_production=CADENCES_HELIO["ETI_BOISSON_HELIO"],
            vitesse_par_produit={k:int(v*c) for k,v in CADENCES_HELIO.items()},
            arret_inter_quart=False,quarts_autorises=list(TypeQuart),setup=sh))
    parc.ajouter_machine(Machine(id="OFFSET-105",nom="RAPIDA 105 4C+vernis",
        type_machine="impression_offset",
        vitesse_production=CADENCES_OFFSET_105["ETI_SUPERMONT_OFFSET"],
        vitesse_par_produit=CADENCES_OFFSET_105,arret_inter_quart=False,
        quarts_autorises=[TypeQuart.MATIN,TypeQuart.APREM],setup=so))
    parc.ajouter_machine(Machine(id="OFFSET-104",nom="RAPIDA 104 5C+vernis",
        type_machine="impression_offset",
        vitesse_production=CADENCES_OFFSET_104["ETI_SUPERMONT_OFFSET"],
        vitesse_par_produit=CADENCES_OFFSET_104,arret_inter_quart=False,
        quarts_autorises=[TypeQuart.MATIN,TypeQuart.APREM],setup=so))
    for mid,nom,vit in [("REFT-ZQ","Refendeuse ZQ-L1300B",24000),("REFT-FQ13","Refendeuse FQ-L1300B",21000),
                        ("REFT-FQ11","Refendeuse FQ-L1100B",18000),("REFT-LB13","Refendeuse FQ-LB1300",21000)]:
        parc.ajouter_machine(Machine(id=mid,nom=nom,type_machine="refente",
            vitesse_production=vit,arret_inter_quart=False,
            quarts_autorises=list(TypeQuart),setup=SetupConfig(temps_defaut_min=30)))
    for l in "ABCD":
        parc.ajouter_machine(Machine(id=f"DEB-{l}",nom=f"Débobineuse DZJ-800 {l}",
            type_machine="debobinage",vitesse_production=500_000,
            arret_inter_quart=False,quarts_autorises=list(TypeQuart),
            setup=SetupConfig(temps_defaut_min=10)))
    parc.ajouter_machine(Machine(id="GAUF-01",nom="Gaufreuse YWJ-1000",
        type_machine="gaufrage",vitesse_production=30_000,arret_inter_quart=False,
        quarts_autorises=[TypeQuart.MATIN,TypeQuart.APREM],
        setup=SetupConfig(temps_defaut_min=45)))
    parc.ajouter_machine(Machine(id="DECOUPE-01",nom="Découpe YYMQJ-200/260",
        type_machine="decoupe_emporte_piece",vitesse_production=20_000,
        arret_inter_quart=False,quarts_autorises=[TypeQuart.MATIN,TypeQuart.APREM],
        setup=SetupConfig(temps_defaut_min=45)))
    parc.ajouter_machine(Machine(id="DECOUPE-02",nom="Découpe LH-415",
        type_machine="decoupe_emporte_piece",vitesse_production=15_000,
        arret_inter_quart=False,quarts_autorises=[TypeQuart.MATIN,TypeQuart.APREM],
        setup=SetupConfig(temps_defaut_min=45)))
    parc.ajouter_machine(Machine(id="EXTRU-01",nom="Extrusion OPTIMEX 60.30",
        type_machine="extrusion",vitesse_production=30_000,
        arret_inter_quart=False,quarts_autorises=list(TypeQuart),
        setup=SetupConfig(temps_defaut_min=120)))
    for mid,nom,vit in [("MAS-137A","Massicot 137A",600_000),("MAS-137B","Massicot 137B",600_000),("MAS-115","Massicot 115",500_000)]:
        parc.ajouter_machine(Machine(id=mid,nom=nom,type_machine="coupe",
            vitesse_production=vit,arret_inter_quart=False,quarts_autorises=list(TypeQuart),
            setup=SetupConfig(temps_defaut_min=15)))
    for i in range(1,6):
        parc.ajouter_machine(Machine(id=f"TABLE-{i}",nom=f"Table {i} manuelle",
            type_machine="operations_manuelles",vitesse_production=5_000,
            arret_inter_quart=True,quarts_autorises=[TypeQuart.MATIN,TypeQuart.APREM],
            setup=SetupConfig(temps_defaut_min=5)))

    T=[ f"TABLE-{i}" for i in range(1,6)]
    R=["REFT-ZQ","REFT-FQ13","REFT-FQ11","REFT-LB13"]
    D=[f"DEB-{l}" for l in "ABCD"]
    M=["MAS-137A","MAS-137B","MAS-115"]
    DC=["DECOUPE-01","DECOUPE-02"]
    H=["HELIO-A","HELIO-B"]
    O=["OFFSET-105","OFFSET-104"]

    parc.ajouter_gamme(GammeOperatoire(id="GAM-FLEX",nom_produit="FILM_EMBALLAGE",operations=[
        Operation(10,"Extrusion",TypeOperation.USINAGE,["EXTRU-01"]),
        Operation(20,"Hélio",TypeOperation.USINAGE,H,parallelisme_autorise=True),
        Operation(30,"Refente",TypeOperation.USINAGE,R,parallelisme_autorise=True),
        Operation(40,"Conditionnement",TypeOperation.CONDITIONNEMENT,T),
    ]))
    parc.ajouter_gamme(GammeOperatoire(id="GAM-ETI-HELIO",nom_produit="ETI_HELIO",operations=[
        Operation(10,"Débobinage",TypeOperation.USINAGE,D,parallelisme_autorise=True),
        Operation(20,"Hélio",TypeOperation.USINAGE,H,parallelisme_autorise=True),
        Operation(30,"Découpe",TypeOperation.USINAGE,DC,parallelisme_autorise=True),
        Operation(40,"Tri & emballage",TypeOperation.CONDITIONNEMENT,T),
    ]))
    parc.ajouter_gamme(GammeOperatoire(id="GAM-ETI-GAUF",nom_produit="ETI_GAUFREE",operations=[
        Operation(10,"Débobinage",TypeOperation.USINAGE,D),
        Operation(20,"Hélio",TypeOperation.USINAGE,H),
        Operation(30,"Gaufrage",TypeOperation.USINAGE,["GAUF-01"]),
        Operation(40,"Découpe",TypeOperation.USINAGE,DC),
        Operation(50,"Tri & emballage",TypeOperation.CONDITIONNEMENT,T),
    ]))
    parc.ajouter_gamme(GammeOperatoire(id="GAM-OFFSET-ETI",nom_produit="ETI_OFFSET",operations=[
        Operation(10,"Offset",TypeOperation.USINAGE,O,parallelisme_autorise=True),
        Operation(20,"Massicot",TypeOperation.USINAGE,M,parallelisme_autorise=True),
        Operation(30,"Tri & emballage",TypeOperation.CONDITIONNEMENT,T),
    ]))
    parc.ajouter_gamme(GammeOperatoire(id="GAM-OFFSET-BOITE",nom_produit="BOITE_OFFSET",operations=[
        Operation(10,"Offset",TypeOperation.USINAGE,O),
        Operation(20,"Découpe",TypeOperation.USINAGE,DC),
        Operation(30,"Assemblage",TypeOperation.CONDITIONNEMENT,T),
    ]))
    parc.ajouter_gamme(GammeOperatoire(id="GAM-REFENTE",nom_produit="FILM_REFENTE",operations=[
        Operation(10,"Débobinage",TypeOperation.USINAGE,D,parallelisme_autorise=True),
        Operation(20,"Refente",TypeOperation.USINAGE,R,parallelisme_autorise=True),
        Operation(30,"Emballage",TypeOperation.CONDITIONNEMENT,T),
    ]))
    parc.calendrier = CalendrierProduction(
        date_debut=MAINTENANT.date(),
        date_fin=(MAINTENANT+timedelta(days=horizon_jours)).date(),
        quarts_actifs=list(TypeQuart),
    )
    return parc


def creer_ofs(parc):
    now = MAINTENANT
    ofs = [
        OrdreFabrication(id="OF-H001",nom_produit="ETI_BOISSON_HELIO",gamme_id="GAM-ETI-HELIO",
            quantite_cible=500_000,taille_lot=250_000,urgence=NiveauUrgence.URGENT,
            date_lancement_souhaitee=now,date_fin_souhaitee=now+timedelta(days=2),
            client="BRASSERIE NATIONALE",reference_commande="CMD-H001",parallelisme_force=True),
        OrdreFabrication(id="OF-H002",nom_produit="ETI_BOISSON_HELIO",gamme_id="GAM-ETI-HELIO",
            quantite_cible=300_000,taille_lot=150_000,urgence=NiveauUrgence.NORMAL,
            date_lancement_souhaitee=now+timedelta(hours=6),date_fin_souhaitee=now+timedelta(days=4),
            client="BRASSERIE NATIONALE",reference_commande="CMD-H002"),
        OrdreFabrication(id="OF-HG001",nom_produit="ETI_COSMETIQUE_HELIO",gamme_id="GAM-ETI-GAUF",
            quantite_cible=200_000,taille_lot=100_000,urgence=NiveauUrgence.ELEVE,
            date_lancement_souhaitee=now+timedelta(hours=2),date_fin_souhaitee=now+timedelta(days=3),
            client="COSMET SARL",reference_commande="CMD-HG001"),
        OrdreFabrication(id="OF-F001",nom_produit="FILM_SNACK",gamme_id="GAM-FLEX",
            quantite_cible=80_000,taille_lot=40_000,urgence=NiveauUrgence.CRITIQUE,
            date_lancement_souhaitee=now,date_fin_souhaitee=now+timedelta(days=2),
            client="SNACK INDUSTRIE",reference_commande="CMD-F001",parallelisme_force=True),
        OrdreFabrication(id="OF-F002",nom_produit="FILM_LESSIVE",gamme_id="GAM-FLEX",
            quantite_cible=50_000,taille_lot=25_000,urgence=NiveauUrgence.NORMAL,
            date_lancement_souhaitee=now+timedelta(days=1),date_fin_souhaitee=now+timedelta(days=5),
            client="PROPRE & NET",reference_commande="CMD-F002"),
        OrdreFabrication(id="OF-O001",nom_produit="ETI_SUPERMONT_OFFSET",gamme_id="GAM-OFFSET-ETI",
            quantite_cible=2_000_000,taille_lot=500_000,urgence=NiveauUrgence.ELEVE,
            date_lancement_souhaitee=now+timedelta(hours=4),date_fin_souhaitee=now+timedelta(days=4),
            client="S.A. SOURCE DU PAYS",reference_commande="CMD-O001",parallelisme_force=True),
        OrdreFabrication(id="OF-O002",nom_produit="ETI_NGOK_OFFSET",gamme_id="GAM-OFFSET-ETI",
            quantite_cible=1_000_000,taille_lot=500_000,urgence=NiveauUrgence.URGENT,
            date_lancement_souhaitee=now,date_fin_souhaitee=now+timedelta(days=2),
            client="PAFIC SARL",reference_commande="CMD-O002",parallelisme_force=True),
        OrdreFabrication(id="OF-OB001",nom_produit="BOITE_PHARMA",gamme_id="GAM-OFFSET-BOITE",
            quantite_cible=100_000,taille_lot=50_000,urgence=NiveauUrgence.ELEVE,
            date_lancement_souhaitee=now+timedelta(hours=3),date_fin_souhaitee=now+timedelta(days=3),
            client="PHARMA PLUS",reference_commande="CMD-OB001"),
        OrdreFabrication(id="OF-R001",nom_produit="FILM_REFENTE",gamme_id="GAM-REFENTE",
            quantite_cible=30_000,taille_lot=15_000,urgence=NiveauUrgence.NORMAL,
            date_lancement_souhaitee=now+timedelta(hours=8),date_fin_souhaitee=now+timedelta(days=3),
            client="EMBAL STOCK",reference_commande="CMD-R001"),
    ]
    print(f"\n  {'OF':<10} {'Produit':<25} {'Client':<22} {'Qté':>10} {'Lot':>10} {'Lots':>5} {'Urgence':<10} {'Deadline'}")
    print(f"  {'─'*110}")
    for of in ofs:
        parc.ajouter_of(of)
        dl = of.date_fin_souhaitee.strftime('%d/%m %H:%M') if of.date_fin_souhaitee else "—"
        print(f"  {of.id:<10} {of.nom_produit:<25} {of.client:<22} "
              f"{of.quantite_cible:>10,} {of.taille_lot:>10,} {of.nb_lots:>5} "
              f"{of.urgence.name:<10} {dl}")


def afficher_parc(parc):
    par_type = {}
    for m in parc.machines.values():
        par_type.setdefault(m.type_machine, []).append(m)
    print(f"\n  {'Type':<30} {'N':>3}  {'IDs'}")
    print(f"  {'─'*68}")
    for typ, mlist in sorted(par_type.items()):
        print(f"  {typ:<30} {len(mlist):>3}  {', '.join(m.id for m in mlist)}")
    print(f"\n  Total : {len(parc.machines)} machines / {len(parc.gammes)} gammes")


# ══════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":

    sep("PARC INDUSTRIEL — 24 machines / 6 gammes")
    afficher_parc(construire_parc())

    # ── Calcul automatique horizon ───────────────────────────────
    sep("ANALYSE DE CHARGE — CALCUL HORIZON AUTOMATIQUE")
    parc_tmp = construire_parc(); creer_ofs(parc_tmp)
    horizon_h = estimer_horizon_necessaire(parc_tmp, marge=1.8)
    cal_jours  = max(90, math.ceil(horizon_h / 24) + 10)
    info(f"Horizon retenu : {horizon_h}h / Calendrier : {cal_jours} jours")

    # ── Scénario 1 ───────────────────────────────────────────────
    sep("SCÉNARIO 1 — Planning nominal (9 OF)")

    sep("SOLVER HEURISTIQUE", car="─")
    parc_h = construire_parc(cal_jours); creer_ofs(parc_h)
    r_h, e_h = planifier_resilient(MoteurOrdonnancement, parc_h, horizon_h, 30, nb_iterations_ls=500)
    if e_h:
        err(f"Heuristique : {e_h[0]}"); print(e_h[1])
    else:
        r_h.afficher_resume()
        afficher_gantt(r_h, largeur=72, par="machine")
        afficher_diagnostic(diagnostiquer_planning(parc_h, r_h, "Heuristique"))

    sep("SOLVER CP-SAT", car="─")
    parc_c = construire_parc(cal_jours); creer_ofs(parc_c)
    r_c, e_c = planifier_resilient(MoteurOrdonnanCPSAT, parc_c, horizon_h, 60)
    if e_c:
        err(f"CP-SAT : {e_c[0]}"); print(e_c[1])
    else:
        r_c.afficher_resume()
        afficher_gantt(r_c, largeur=72, par="machine")
        afficher_diagnostic(diagnostiquer_planning(parc_c, r_c, "CP-SAT"))

    if r_h and r_c:
        sep("COMPARATIF HEURISTIQUE vs CP-SAT")
        mk_h, mk_c = r_h.makespan_minutes, r_c.makespan_minutes
        gain = (mk_h - mk_c) / mk_h * 100 if mk_h else 0
        print(f"\n  {'Métrique':<35} {'Heuristique':>14}  {'CP-SAT':>14}  {'Δ':>8}")
        print(f"  {'─'*70}")
        print(f"  {'Makespan':<35} {mk_h//60:>11}h{mk_h%60:02d}m  {mk_c//60:>11}h{mk_c%60:02d}m  {gain:>+6.1f}%")
        print(f"  {'OF en retard':<35} {r_h.nb_of_en_retard:>14}  {r_c.nb_of_en_retard:>14}")
        print(f"  {'Retard cumulé (min)':<35} {r_h.retard_total_minutes:>14}  {r_c.retard_total_minutes:>14}")
        print(f"  {'Temps calcul (ms)':<35} {r_h.temps_calcul_sec*1000:>13.0f}  {r_c.temps_calcul_sec*1000:>13.0f}")
        print(f"\n  {'Machine':<14} {'Type':<28} {'H':>7}  {'C':>7}  {'Δ':>6}")
        print(f"  {'─'*62}")
        for mid in sorted(parc_h.machines):
            m = parc_h.machines[mid]
            th = r_h.taux_utilisation_machines.get(mid, 0)
            tc = r_c.taux_utilisation_machines.get(mid, 0)
            if th > 0 or tc > 0:
                delta = tc - th
                arrow = "↑" if delta > 2 else ("↓" if delta < -2 else "≈")
                print(f"  {mid:<14} {m.type_machine:<28} {th:>5.1f}%  {tc:>5.1f}%  {arrow}{abs(delta):.0f}pt")

    # ── Scénario 2 aléas ─────────────────────────────────────────
    sep("SCÉNARIO 2 — Panne HELIO-A + maintenance GAUF-01")
    parc_b = construire_parc(cal_jours); creer_ofs(parc_b)
    print("\n  🔴 Panne HELIO-A (3h, 1h après démarrage) — rupture racle")
    parc_b.declarer_panne("HELIO-A", duree_estimee_min=180,
        debut=MAINTENANT+timedelta(hours=1), severite=SeveriteAlea.MAJEURE,
        note="Rupture racle couleur n°4")
    print("  🔧 Maintenance GAUF-01 (90min, dans 4h)")
    parc_b.planifier_maintenance("GAUF-01", debut=MAINTENANT+timedelta(hours=4),
        duree_min=90, description="Nettoyage cylindres gaufreurs")
    parc_b.registre_aleas.resume()

    r_b, e_b = planifier_resilient(MoteurOrdonnanCPSAT, parc_b, horizon_h, 60)
    if e_b:
        err(f"CP-SAT aléas : {e_b[0]}"); print(e_b[1])
    else:
        r_b.afficher_resume()
        afficher_gantt(r_b, largeur=72, par="machine")
        afficher_diagnostic(diagnostiquer_planning(parc_b, r_b, "CP-SAT (aléas)"))
        if r_c:
            delta_mk = r_b.makespan_minutes - r_c.makespan_minutes
            print(f"\n  Impact aléas : makespan +{delta_mk}min | "
                  f"retards {r_c.nb_of_en_retard} → {r_b.nb_of_en_retard}")

    # ── Résumé ───────────────────────────────────────────────────
    sep("RÉSUMÉ EXÉCUTIF — PRÊT POUR AGENT LLM", car="═")
    print(f"""
  24 machines / 6 gammes / 9 OF
  Horizon auto-calculé : {horizon_h}h | Calendrier : {cal_jours}j
  Backend : {'OR-Tools (production)' if 'ORTOOLS' in str(type(r_c)) or (r_c and 'stub' not in r_c.strategie_utilisee.lower()) else 'Stub Python'}
  """)
    if r_h: ok(f"Heuristique : {r_h.makespan_minutes//60}h{r_h.makespan_minutes%60:02d}m, {r_h.nb_of_en_retard} retard(s), {r_h.temps_calcul_sec*1000:.0f}ms")
    if r_c: ok(f"CP-SAT      : {r_c.makespan_minutes//60}h{r_c.makespan_minutes%60:02d}m, {r_c.nb_of_en_retard} retard(s), {r_c.temps_calcul_sec*1000:.0f}ms")
    print("""
  ✅ Jamais de crash — infaisabilité détectée proprement
  ✅ Horizon calculé dynamiquement (charge réelle × 1.8)
  ✅ Calendrier auto-extensible (plus de ValueError)
  ✅ Diagnostic LLM-ready : KPIs, goulots, causes, recommandations
  ✅ Gestion aléas : panne + maintenance absorbées

  → PRÊT POUR demo_llm.py
    """)