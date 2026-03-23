"""
api/routers.py
Tous les routers FastAPI — parc, OF, planning, aléas, ARIA.
"""

from __future__ import annotations
import math
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, BackgroundTasks

from api.schemas import (
    OFCreate, OFUpdate, OFResponse,
    MachineResponse, MachineCreate, MachineUpdate,
    GammeCreate, GammeUpdate,
    PlanningRequest, PlanningResponse, GanttResponse, TacheResponse,
    PanneRequest, MaintenanceRequest, AleaResponse,
    AriaMessageRequest, AriaMessageResponse,
)
from api.ws import ws_manager

# Palette couleurs Gantt (même que gantt.py)
COULEURS_HTML = [
    "#4e79a7","#f28e2b","#e15759","#76b7b2","#59a14f",
    "#edc948","#b07aa1","#ff9da7","#9c755f","#bab0ac",
]

def _state(request: Request):
    return request.app.state.aps


# ══════════════════════════════════════════════════════════════
# UTILITAIRES DE SÉRIALISATION
# ══════════════════════════════════════════════════════════════

def _ser_of(of) -> OFResponse:
    return OFResponse(
        id=of.id,
        nom_produit=of.nom_produit,
        gamme_id=of.gamme_id,
        quantite_cible=of.quantite_cible,
        taille_lot=of.taille_lot,
        nb_lots=of.nb_lots,
        urgence=of.urgence.name,
        statut=of.statut.value,
        client=getattr(of, "client", ""),
        reference_commande=getattr(of, "reference_commande", ""),
        date_lancement_souhaitee=of.date_lancement_souhaitee,
        date_fin_souhaitee=of.date_fin_souhaitee,
        parallelisme_force=of.parallelisme_force,
        en_retard=of.en_retard,
        poids_priorite=of.poids_priorite,
        taux_avancement=of.taux_avancement,
        notes=of.notes or "",
    )


def _ser_machine(m, parc) -> MachineResponse:
    dispo, _ = parc.registre_aleas.machine_disponible_a(m.id, datetime.now())
    return MachineResponse(
        id=m.id,
        nom=m.nom,
        type_machine=m.type_machine,
        vitesse_u_par_h=m.vitesse_production,
        statut=m.statut.value,
        disponible=dispo,
        quarts_autorises=[q.value for q in m.quarts_autorises],
        arret_inter_quart=m.arret_inter_quart,
        setup_defaut_min=m.setup.temps_defaut_min,
    )


def _ser_tache(t) -> TacheResponse:
    setup_fin = None
    if t.debut_planifie and t.setup_min:
        from datetime import timedelta
        setup_fin = t.debut_planifie + timedelta(minutes=t.setup_min)
    en_retard = bool(t.deadline and t.fin_planifiee and t.fin_planifiee > t.deadline)
    return TacheResponse(
        id=t.id,
        of_id=t.of_id,
        machine=t.machine_assignee,
        numero_operation=t.numero_operation,
        nom_operation=t.nom_operation,
        debut=t.debut_planifie,
        fin=t.fin_planifiee,
        setup_fin=setup_fin,
        duree_min=t.duree_min,
        setup_min=t.setup_min,
        deadline=t.deadline,
        en_retard=en_retard,
        planifiee=t.debut_planifie is not None,
    )


def _ser_alea(a) -> AleaResponse:
    return AleaResponse(
        id=a.id,
        machine_id=a.machine_id,
        type_alea=a.type_alea.value,
        severite=a.severite.name,
        debut=a.debut,
        fin_estimee=a.fin_estimee,
        duree_estimee_min=a.duree_estimee_min,
        description=a.description or "",
        resolu=a.est_resolu,
    )


# ══════════════════════════════════════════════════════════════
# ROUTER : PARC
# ══════════════════════════════════════════════════════════════

parc_router = APIRouter()


@parc_router.get("", summary="État global du parc")
def get_parc(request: Request):
    st = _state(request)
    etat = st.parc.etat_parc()
    return {
        "nom": st.parc.nom,
        "nb_machines": etat["nb_machines_total"],
        "machines_par_statut": etat["machines_par_statut"],
        "nb_of": etat["nb_of_total"],
        "of_par_statut": etat["of_par_statut"],
        "of_urgents": etat["nb_of_urgents"],
        "of_en_retard": etat["nb_of_en_retard"],
        "aleas_actifs": len(st.parc.registre_aleas.aleas_actifs()),
        "planning_disponible": st.dernier_resultat is not None,
    }


@parc_router.get("/machines", summary="Liste des machines", response_model=list[MachineResponse])
def list_machines(request: Request):
    st = _state(request)
    return [_ser_machine(m, st.parc) for m in st.parc.machines.values()]


@parc_router.get("/machines/{machine_id}", summary="Détail d'une machine", response_model=MachineResponse)
def get_machine(machine_id: str, request: Request):
    st = _state(request)
    m = st.parc.machines.get(machine_id)
    if not m:
        raise HTTPException(404, f"Machine '{machine_id}' introuvable.")
    return _ser_machine(m, st.parc)


@parc_router.put("/machines/{machine_id}", summary="Modifier une machine")
async def update_machine(machine_id: str, body: MachineUpdate, request: Request):
    st = _state(request)
    m = st.parc.machines.get(machine_id)
    if not m:
        raise HTTPException(404, f"Machine '{machine_id}' introuvable.")

    modifs = []
    if body.vitesse_production is not None:
        m.vitesse_production = body.vitesse_production
        modifs.append(f"vitesse → {body.vitesse_production}")
    if body.quarts_autorises is not None:
        from models import TypeQuart
        m.quarts_autorises = [TypeQuart(q) for q in body.quarts_autorises]
        modifs.append(f"quarts → {body.quarts_autorises}")

    await ws_manager.broadcast("machine_modifiee", {"machine_id": machine_id, "modifs": modifs})
    return {"machine_id": machine_id, "modifs": modifs}




@parc_router.post("/machines", summary="Créer une nouvelle machine", status_code=201)
async def create_machine(body: MachineCreate, request: Request):
    st = _state(request)
    if body.id in st.parc.machines:
        raise HTTPException(409, f"Machine '{body.id}' existe déjà.")
    from models.machine import Machine, SetupConfig
    from models.quart import TypeQuart
    try:
        quarts = [TypeQuart(q) for q in body.quarts_autorises]
    except Exception:
        quarts = []
    m = Machine(
        id=body.id, nom=body.nom, type_machine=body.type_machine,
        vitesse_production=body.vitesse_production,
        quarts_autorises=quarts,
        arret_inter_quart=body.arret_inter_quart,
        setup=SetupConfig(temps_defaut_min=body.setup_defaut_min),
    )
    st.parc.machines[body.id] = m
    await ws_manager.broadcast("machine_creee", {"machine_id": body.id})
    return _ser_machine(m, st.parc)


@parc_router.delete("/machines/{machine_id}", summary="Supprimer une machine", status_code=204)
async def delete_machine(machine_id: str, request: Request):
    st = _state(request)
    if machine_id not in st.parc.machines:
        raise HTTPException(404, f"Machine '{machine_id}' introuvable.")
    del st.parc.machines[machine_id]
    await ws_manager.broadcast("machine_supprimee", {"machine_id": machine_id})


@parc_router.post("/gammes", summary="Créer une gamme", status_code=201)
async def create_gamme(body: GammeCreate, request: Request):
    st = _state(request)
    if body.id in st.parc.gammes:
        raise HTTPException(409, f"Gamme '{body.id}' existe déjà.")
    from models.gamme import Gamme, Operation, TypeOperation
    ops = []
    for op in body.operations:
        try:
            ttype = TypeOperation(op.type_op)
        except Exception:
            ttype = TypeOperation.AUTRE
        ops.append(Operation(
            numero=op.numero, nom=op.nom, type_op=ttype,
            machines_compatibles=op.machines_compatibles,
            temps_unitaire_base_min=op.temps_unitaire_base_min,
            parallelisme_autorise=op.parallelisme_autorise,
            bloquante=op.bloquante,
        ))
    g = Gamme(id=body.id, nom_produit=body.nom_produit, version=body.version, operations=ops)
    st.parc.gammes[body.id] = g
    await ws_manager.broadcast("gamme_creee", {"gamme_id": body.id})
    return {"id": g.id, "nom_produit": g.nom_produit, "version": g.version, "nb_operations": g.nb_operations()}


@parc_router.put("/gammes/{gamme_id}", summary="Modifier une gamme")
async def update_gamme(gamme_id: str, body: GammeUpdate, request: Request):
    st = _state(request)
    g = st.parc.gammes.get(gamme_id)
    if not g:
        raise HTTPException(404, f"Gamme '{gamme_id}' introuvable.")
    if body.nom_produit is not None:
        g.nom_produit = body.nom_produit
    if body.version is not None:
        g.version = body.version
    if body.operations is not None:
        from models.gamme import Operation, TypeOperation
        ops = []
        for op in body.operations:
            try:
                ttype = TypeOperation(op.type_op)
            except Exception:
                ttype = TypeOperation.AUTRE
            ops.append(Operation(
                numero=op.numero, nom=op.nom, type_op=ttype,
                machines_compatibles=op.machines_compatibles,
                temps_unitaire_base_min=op.temps_unitaire_base_min,
                parallelisme_autorise=op.parallelisme_autorise,
                bloquante=op.bloquante,
            ))
        g.operations = ops
    await ws_manager.broadcast("gamme_modifiee", {"gamme_id": gamme_id})
    return {"gamme_id": gamme_id, "nb_operations": g.nb_operations()}


@parc_router.delete("/gammes/{gamme_id}", summary="Supprimer une gamme", status_code=204)
async def delete_gamme(gamme_id: str, request: Request):
    st = _state(request)
    if gamme_id not in st.parc.gammes:
        raise HTTPException(404, f"Gamme '{gamme_id}' introuvable.")
    del st.parc.gammes[gamme_id]
    await ws_manager.broadcast("gamme_supprimee", {"gamme_id": gamme_id})

@parc_router.get("/gammes", summary="Liste des gammes opératoires")
def list_gammes(request: Request):
    st = _state(request)
    result = []
    for g in st.parc.gammes.values():
        result.append({
            "id": g.id,
            "produit": g.nom_produit,
            "version": g.version,
            "nb_operations": g.nb_operations(),
            "operations": [
                {
                    "numero": op.numero,
                    "nom": op.nom,
                    "type": op.type_op.value,
                    "machines": op.machines_compatibles,
                    "parallelisme": op.parallelisme_autorise,
                }
                for op in sorted(g.operations, key=lambda o: o.numero)
            ],
        })
    return result


# ══════════════════════════════════════════════════════════════
# ROUTER : OF
# ══════════════════════════════════════════════════════════════

of_router = APIRouter()


@of_router.get("", summary="Liste des OF", response_model=list[OFResponse])
def list_of(
    request:  Request,
    urgence:  Optional[str] = None,
    statut:   Optional[str] = None,
    en_retard: Optional[bool] = None,
):
    st = _state(request)
    ofs = list(st.parc.ordres_fabrication.values())
    if urgence:
        ofs = [o for o in ofs if o.urgence.name == urgence.upper()]
    if statut:
        ofs = [o for o in ofs if o.statut.value == statut]
    if en_retard is not None:
        ofs = [o for o in ofs if o.en_retard == en_retard]
    # Tri par priorité décroissante
    ofs.sort(key=lambda o: -o.poids_priorite)
    return [_ser_of(o) for o in ofs]


@of_router.post("", summary="Créer un OF", response_model=OFResponse, status_code=201)
async def create_of(body: OFCreate, request: Request):
    from models import OrdreFabrication, NiveauUrgence
    st = _state(request)

    urgence_map = {
        "NORMAL": NiveauUrgence.NORMAL,
        "ELEVE":  NiveauUrgence.ELEVE,
        "URGENT": NiveauUrgence.URGENT,
        "CRITIQUE": NiveauUrgence.CRITIQUE,
    }

    # Vérifications
    if body.gamme_id not in st.parc.gammes:
        # Tentative de déduction depuis le produit
        g = st.parc.get_gamme_produit(body.nom_produit)
        if g:
            body.gamme_id = g.id
        else:
            raise HTTPException(422, f"Gamme '{body.gamme_id}' introuvable. "
                                     f"Gammes disponibles : {list(st.parc.gammes.keys())}")

    of_id = body.id or f"OF-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    if of_id in st.parc.ordres_fabrication:
        raise HTTPException(409, f"OF '{of_id}' existe déjà.")

    lot = body.taille_lot or body.quantite_cible
    of = OrdreFabrication(
        id=of_id,
        nom_produit=body.nom_produit,
        gamme_id=body.gamme_id,
        quantite_cible=body.quantite_cible,
        taille_lot=lot,
        unite=body.unite,
        urgence=urgence_map.get(body.urgence.upper(), NiveauUrgence.NORMAL),
        client=body.client,
        reference_commande=body.reference_commande,
        date_lancement_souhaitee=body.date_lancement_souhaitee,
        date_fin_souhaitee=body.date_fin_souhaitee,
        parallelisme_force=body.parallelisme_force,
        machines_forcees={int(k): v for k, v in body.machines_forcees.items()},
        machines_interdites=body.machines_interdites,
        notes=body.notes,
    )

    warnings = st.parc.ajouter_of(of)
    await ws_manager.broadcast("of_cree", {"of_id": of_id, "produit": body.nom_produit,
                                            "urgence": body.urgence, "warnings": warnings})
    return _ser_of(of)


@of_router.get("/{of_id}", summary="Détail d'un OF", response_model=OFResponse)
def get_of(of_id: str, request: Request):
    st = _state(request)
    if of_id not in st.parc.ordres_fabrication:
        raise HTTPException(404, f"OF '{of_id}' introuvable.")
    return _ser_of(st.parc.ordres_fabrication[of_id])


@of_router.put("/{of_id}", summary="Modifier un OF", response_model=OFResponse)
async def update_of(of_id: str, body: OFUpdate, request: Request):
    from models import NiveauUrgence
    st = _state(request)
    if of_id not in st.parc.ordres_fabrication:
        raise HTTPException(404, f"OF '{of_id}' introuvable.")

    of = st.parc.ordres_fabrication[of_id]
    modifs = []

    if body.quantite_cible is not None:
        of.quantite_cible = body.quantite_cible
        of.generer_lots()
        modifs.append(f"quantite → {body.quantite_cible}")
    if body.urgence is not None:
        of.urgence = NiveauUrgence[body.urgence.upper()]
        modifs.append(f"urgence → {body.urgence}")
    if body.date_fin_souhaitee is not None:
        of.date_fin_souhaitee = body.date_fin_souhaitee
        modifs.append(f"deadline → {body.date_fin_souhaitee}")
    if body.parallelisme_force is not None:
        of.parallelisme_force = body.parallelisme_force
        modifs.append(f"parallelisme_force → {body.parallelisme_force}")
    if body.notes is not None:
        of.notes = (of.notes or "") + f"\n[{datetime.now():%d/%m %H:%M}] {body.notes}"

    await ws_manager.broadcast("of_modifie", {"of_id": of_id, "modifs": modifs})
    return _ser_of(of)


@of_router.delete("/{of_id}", summary="Supprimer un OF", status_code=204)
async def delete_of(of_id: str, request: Request):
    st = _state(request)
    if of_id not in st.parc.ordres_fabrication:
        raise HTTPException(404, f"OF '{of_id}' introuvable.")
    del st.parc.ordres_fabrication[of_id]
    await ws_manager.broadcast("of_supprime", {"of_id": of_id})


# ══════════════════════════════════════════════════════════════
# ROUTER : PLANNING
# ══════════════════════════════════════════════════════════════

planning_router = APIRouter()


def _calculer_horizon_auto(parc, marge=1.8) -> int:
    charge: dict[str, float] = {}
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
    nb = {}
    for m in parc.machines.values():
        nb[m.type_machine] = nb.get(m.type_machine, 0) + 1
    if not charge:
        return 168
    max_eff = max(ch / nb.get(mt, 1) for mt, ch in charge.items())
    return max(72, math.ceil(max_eff * marge) + 48)


async def _run_planning(st, body: PlanningRequest):
    """Tâche de fond — lance le solver et broadcast le résultat."""
    from solver import MoteurOrdonnancement, MoteurOrdonnanCPSAT
    import traceback

    st.set_planning_en_cours(True)
    await ws_manager.broadcast("planning_start", {"solver": body.solver})

    try:
        horizon = body.horizon_heures if body.horizon_heures > 0 \
                  else _calculer_horizon_auto(st.parc)

        if body.solver.lower() in ("cpsat", "cp-sat"):
            moteur = MoteurOrdonnanCPSAT(
                parc=st.parc,
                horizon_heures=horizon,
                timeout_sec=body.timeout_sec,
            )
        else:
            moteur = MoteurOrdonnancement(
                parc=st.parc,
                horizon_heures=horizon,
                timeout_sec=body.timeout_sec,
                nb_iterations_ls=body.iterations_ls,
            )

        resultat = moteur.planifier(of_ids=body.of_ids)
        st.dernier_resultat = resultat

        non_plan = [t for t in resultat.taches if not t.debut_planifie]
        await ws_manager.broadcast("planning_done", {
            "solver":        body.solver,
            "makespan_h":    round(resultat.makespan_minutes / 60, 1),
            "of_en_retard":  resultat.nb_of_en_retard,
            "retard_total_h": round(resultat.retard_total_minutes / 60, 1),
            "calcul_ms":     round(resultat.temps_calcul_sec * 1000),
            "non_planifiees": len(non_plan),
            "horizon_h":     horizon,
        })

    except Exception as e:
        await ws_manager.broadcast("planning_error", {"error": str(e)})
        raise
    finally:
        st.set_planning_en_cours(False)


@planning_router.post("/lancer", summary="Lancer le solver en arrière-plan")
async def lancer_planning(body: PlanningRequest, request: Request,
                          background_tasks: BackgroundTasks):
    st = _state(request)
    if st.planning_en_cours:
        raise HTTPException(409, "Un planning est déjà en cours de calcul.")
    if not st.parc.of_a_planifier():
        raise HTTPException(422, "Aucun OF à planifier.")

    background_tasks.add_task(_run_planning, st, body)

    horizon_est = body.horizon_heures or _calculer_horizon_auto(st.parc)
    return {
        "message":     "Planning lancé en arrière-plan.",
        "solver":      body.solver,
        "horizon_h":   horizon_est,
        "nb_of":       len(st.parc.of_a_planifier()),
        "ws_event":    "planning_done",
    }


@planning_router.get("/resultat", summary="Dernier résultat du solver",
                     response_model=PlanningResponse)
def get_resultat(request: Request):
    st = _state(request)
    if not st.dernier_resultat:
        raise HTTPException(404, "Aucun planning calculé. Appeler POST /planning/lancer d'abord.")
    r = st.dernier_resultat
    non_plan = [t for t in r.taches if not t.debut_planifie]
    planif   = [t for t in r.taches if t.debut_planifie]
    return PlanningResponse(
        makespan_h=round(r.makespan_minutes / 60, 1),
        of_en_retard=r.nb_of_en_retard,
        retard_total_h=round(r.retard_total_minutes / 60, 1),
        temps_calcul_ms=round(r.temps_calcul_sec * 1000, 1),
        strategie=r.strategie_utilisee,
        nb_taches_total=len(r.taches),
        nb_taches_planifiees=len(planif),
        nb_taches_non_planifiees=len(non_plan),
        taux_utilisation=r.taux_utilisation_machines,
        warnings=r.warnings,
    )


@planning_router.get("/gantt", summary="Données Gantt JSON pour le frontend",
                     response_model=GanttResponse)
def get_gantt(request: Request):
    st = _state(request)
    if not st.dernier_resultat:
        raise HTTPException(404, "Aucun planning calculé.")

    r = st.dernier_resultat
    planif   = [t for t in r.taches if t.debut_planifie]
    non_plan = [t for t in r.taches if not t.debut_planifie]

    if not planif:
        raise HTTPException(422, "Aucune tâche planifiée dans le résultat.")

    of_ids   = sorted(set(t.of_id for t in planif))
    palette  = {oid: COULEURS_HTML[i % len(COULEURS_HTML)]
                for i, oid in enumerate(of_ids)}
    machines = sorted(set(t.machine_assignee for t in planif if t.machine_assignee))

    return GanttResponse(
        t_min=min(t.debut_planifie for t in planif),
        t_max=max(t.fin_planifiee  for t in planif),
        machines=machines,
        taches=[_ser_tache(t) for t in planif],
        non_planifiees=[_ser_tache(t) for t in non_plan],
        of_ids=of_ids,
        palette=palette,
        taux_utilisation=r.taux_utilisation_machines,
    )


@planning_router.get("/non-planifiees", summary="Tâches non planifiées avec analyse")
def get_non_planifiees(request: Request):
    st = _state(request)
    if not st.dernier_resultat:
        raise HTTPException(404, "Aucun planning calculé.")

    non_plan = [t for t in st.dernier_resultat.taches if not t.debut_planifie]
    by_of: dict[str, list] = {}
    for t in non_plan:
        by_of.setdefault(t.of_id, []).append(t)

    result = []
    for of_id, taches in sorted(by_of.items()):
        of = st.parc.ordres_fabrication.get(of_id)
        result.append({
            "of_id":    of_id,
            "produit":  of.nom_produit if of else "?",
            "urgence":  of.urgence.name if of else "?",
            "ops_manquantes": [
                {"numero": t.numero_operation, "nom": t.nom_operation}
                for t in sorted(taches, key=lambda x: x.numero_operation)
            ],
            "cause_probable": (
                "Horizon trop court — augmenter horizon_heures"
                if len(taches) > 1 else
                "Machines incompatibles avec les quarts définis"
            ),
        })
    return {"nb_taches": len(non_plan), "nb_of_concernes": len(by_of), "details": result}


# ══════════════════════════════════════════════════════════════
# ROUTER : ALÉAS
# ══════════════════════════════════════════════════════════════

aleas_router = APIRouter()


@aleas_router.get("", summary="Aléas actifs", response_model=list[AleaResponse])
def list_aleas(request: Request):
    st = _state(request)
    return [_ser_alea(a) for a in st.parc.registre_aleas.aleas_actifs()]


@aleas_router.post("/panne", summary="Déclarer une panne machine", status_code=201)
async def declarer_panne(body: PanneRequest, request: Request):
    from models import SeveriteAlea

    st = _state(request)
    if body.machine_id not in st.parc.machines:
        raise HTTPException(404, f"Machine '{body.machine_id}' introuvable.")

    sev_map = {
        "MINEURE":  SeveriteAlea.MINEURE,
        "MODEREE":  SeveriteAlea.MODEREE,
        "MAJEURE":  SeveriteAlea.MAJEURE,
        "CRITIQUE": SeveriteAlea.CRITIQUE,
    }
    severite = sev_map.get(body.severite.upper(), SeveriteAlea.MODEREE)

    kwargs = dict(
        machine_id=body.machine_id,
        duree_estimee_min=body.duree_estimee_min,
        note=body.description,
        severite=severite,
    )
    if body.debut:
        kwargs["debut"] = body.debut

    alea, of_impactes = st.parc.declarer_panne(**kwargs)

    await ws_manager.broadcast("panne_declaree", {
        "machine_id":   body.machine_id,
        "fin_estimee":  alea.fin_estimee.isoformat(),
        "severite":     body.severite,
        "of_impactes":  of_impactes,
    })
    return {**_ser_alea(alea).model_dump(), "of_impactes": of_impactes,
            "message": f"Panne enregistrée — retour estimé {alea.fin_estimee:%d/%m %H:%M}"}


@aleas_router.post("/maintenance", summary="Planifier une maintenance préventive", status_code=201)
async def planifier_maintenance(body: MaintenanceRequest, request: Request):
    st = _state(request)
    if body.machine_id not in st.parc.machines:
        raise HTTPException(404, f"Machine '{body.machine_id}' introuvable.")

    aleas = st.parc.planifier_maintenance(
        machine_id=body.machine_id,
        debut=body.debut,
        duree_min=body.duree_min,
        description=body.description,
        recurrente=body.recurrente,
        periodicite_jours=body.periodicite_jours,
        nb_occurrences=body.nb_occurrences,
    )
    await ws_manager.broadcast("maintenance_planifiee", {
        "machine_id": body.machine_id,
        "nb":         len(aleas),
        "debut":      body.debut.isoformat(),
    })
    return {
        "message":         f"{len(aleas)} maintenance(s) planifiée(s).",
        "maintenances":    [_ser_alea(a).model_dump() for a in aleas],
    }


@aleas_router.delete("/{alea_id}", summary="Résoudre / supprimer un aléa")
async def resoudre_alea(alea_id: str, request: Request):
    st = _state(request)
    # Chercher l'aléa
    alea = next((a for a in st.parc.registre_aleas.aleas_actifs() if a.id == alea_id), None)
    if not alea:
        raise HTTPException(404, f"Aléa '{alea_id}' introuvable ou déjà résolu.")

    machine_id = alea.machine_id
    resolus = st.parc.resoudre_panne(machine_id=machine_id)

    await ws_manager.broadcast("panne_resolue", {"machine_id": machine_id,
                                                   "nb_resolus": len(resolus)})
    return {"message": f"{len(resolus)} aléa(s) clôturé(s) sur {machine_id}."}


# ══════════════════════════════════════════════════════════════
# ROUTER : ARIA
# ══════════════════════════════════════════════════════════════

aria_router = APIRouter()


@aria_router.post("/message", summary="Envoyer un message à ARIA",
                  response_model=AriaMessageResponse)
async def aria_message(body: AriaMessageRequest, request: Request):
    st = _state(request)
    agent = st.agent

    reponse = agent.traiter(body.message)

    resultat_action = None
    action_executee = False

    if body.auto_executer and reponse.est_executable() and not reponse.necessite_confirmation:
        resultat_action = agent.executer(reponse)
        action_executee = True

        # ── Synchroniser le résultat planning dans AppState ─────────────────
        # _exec_lancer_planning stocke dans agent.dernier_resultat mais pas
        # dans st.dernier_resultat → GET /planning/gantt ne trouvait rien.
        if (reponse.intention.value == "lancer_planning"
                and resultat_action
                and resultat_action.get("succes")
                and agent.dernier_resultat is not None):
            st.dernier_resultat = agent.dernier_resultat

        # Broadcast selon l'intention
        event_map = {
            "creer_of":          "of_cree",
            "modifier_of":       "of_modifie",
            "declarer_panne":    "panne_declaree",
            "resoudre_panne":    "panne_resolue",
        }
        ev = event_map.get(reponse.intention.value)
        if ev:
            await ws_manager.broadcast(ev, resultat_action or {})

        # Pour le planning : broadcaster planning_done (pas planning_start)
        # pour que le frontend rafraîchisse le Gantt automatiquement via WS
        if reponse.intention.value == "lancer_planning" and resultat_action:
            if resultat_action.get("succes"):
                await ws_manager.broadcast("planning_done", {
                    "solver":          resultat_action.get("solver_type", "aria"),
                    "makespan_h":      resultat_action.get("makespan_h", 0),
                    "of_en_retard":    resultat_action.get("of_en_retard", 0),
                    "retard_total_h":  resultat_action.get("retard_total_h", 0),
                    "calcul_ms":       resultat_action.get("temps_calcul_ms", 0),
                    "source":          "aria",
                })
            else:
                await ws_manager.broadcast("planning_error", {
                    "error": resultat_action.get("message", "Erreur inconnue")
                })

    return AriaMessageResponse(
        intention=reponse.intention.value,
        confiance=reponse.confiance,
        valide=reponse.validation.valide,
        message_utilisateur=reponse.message_utilisateur,
        erreurs=reponse.validation.erreurs,
        avertissements=reponse.validation.avertissements,
        suggestions=reponse.validation.suggestions,
        necessite_confirmation=reponse.necessite_confirmation,
        message_confirmation=reponse.message_confirmation,
        action_executee=action_executee,
        resultat_action=resultat_action,
    )


@aria_router.get("/historique", summary="Historique de la conversation ARIA")
def aria_historique(request: Request):
    st = _state(request)
    return {"historique": st.agent.historique}


@aria_router.delete("/historique", summary="Réinitialiser la conversation ARIA")
def aria_reset(request: Request):
    st = _state(request)
    st.agent.historique.clear()
    return {"message": "Historique effacé."}

@aria_router.get("/info", summary="Informations sur le provider LLM actif")
def aria_info(request: Request):
    st = _state(request)
    from llm.client import DEFAULT_MODELS, detect_provider
    client = st.agent._client
    return {
        "provider":           client.provider,
        "model":              client.model,
        "providers_disponibles": {
            "groq":      {
                "configuré": bool(__import__("os").environ.get("GROQ_API_KEY")),
                "modele_defaut": DEFAULT_MODELS["groq"],
                "description": "Groq Cloud — LLaMA ultra-rapide (défaut recommandé)",
            },
            "anthropic": {
                "configuré": bool(__import__("os").environ.get("ANTHROPIC_API_KEY")),
                "modele_defaut": DEFAULT_MODELS["anthropic"],
                "description": "Anthropic Claude — très bon raisonnement",
            },
            "ollama": {
                "configuré": client.provider == "ollama",
                "modele_defaut": DEFAULT_MODELS["ollama"],
                "description": "Ollama local — 100% privé, sans clé API",
            },
        },
        "config_env": {
            "LLM_PROVIDER":      __import__("os").environ.get("LLM_PROVIDER", "(auto)"),
            "OLLAMA_BASE_URL":   __import__("os").environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        },
    }


@aria_router.put("/config", summary="Changer de provider LLM à chaud")
async def aria_config(
    request: Request,
    provider: str,
    model: Optional[str] = None,
):
    """
    Change le provider LLM sans redémarrer le serveur.
    provider : 'groq' | 'anthropic' | 'ollama'
    model    : optionnel — laissez vide pour le modèle par défaut
    """
    from llm.client import LLMClient, DEFAULT_MODELS
    st = _state(request)

    provider = provider.lower()
    if provider not in ("groq", "anthropic", "ollama", "mock"):
        raise HTTPException(400, f"Provider inconnu : {provider}. Valeurs valides : groq, anthropic, ollama")

    new_client = LLMClient(provider=provider, model=model)
    st.agent._client = new_client
    st.agent.historique.clear()   # reset contexte au changement de provider

    await ws_manager.broadcast("aria_config_changed", {
        "provider": new_client.provider,
        "model":    new_client.model,
    })

    return {
        "message":  f"Provider changé → {new_client.provider} / {new_client.model}",
        "provider": new_client.provider,
        "model":    new_client.model,
    }