"""
llm/contexte.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Sérialise l'état courant du parc en un contexte lisible par le LLM.

Le LLM a besoin de connaître :
  - Les machines disponibles (id, vitesse, statut, quarts)
  - Les gammes opératoires (produit, opérations, machines requises)
  - Les OF en cours / en attente (id, produit, quantité, urgence, délais)
  - Les aléas actifs (pannes, maintenances)

Tout est sérialisé en JSON structuré injecté dans le system prompt.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
import json
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from models import ParcIndustriel


def serialiser_parc(parc: "ParcIndustriel") -> dict:
    """Transforme le parc en dict JSON-sérialisable pour le LLM."""
    now = datetime.now()

    # ── Machines ──────────────────────────────────────────────
    machines = []
    for m in parc.machines.values():
        dispo, alea = parc.registre_aleas.machine_disponible_a(m.id, now)
        prochain_dispo = None
        if not dispo and alea:
            prochain_dispo = alea.fin_effective.strftime("%d/%m %H:%M")

        machines.append({
            "id": m.id,
            "nom": m.nom,
            "type": m.type_machine,
            "vitesse_u_par_h": m.vitesse_production,
            "statut": m.statut.value,
            "disponible": dispo,
            "prochain_disponible": prochain_dispo,
            "arret_inter_quart": m.arret_inter_quart,
            "quarts_autorises": [q.value for q in m.quarts_autorises],
            "setup_defaut_min": m.setup.temps_defaut_min,
        })

    # ── Gammes ────────────────────────────────────────────────
    gammes = []
    for g in parc.gammes.values():
        if not g.actif:
            continue
        ops = []
        for op in sorted(g.operations, key=lambda o: o.numero):
            ops.append({
                "numero": f"OP{op.numero:02d}",
                "nom": op.nom,
                "type": op.type_op.value,
                "machines_compatibles": op.machines_compatibles,
                "parallelisme_possible": op.parallelisme_autorise,
            })
        gammes.append({
            "id": g.id,
            "produit": g.nom_produit,
            "version": g.version,
            "nb_operations": g.nb_operations(),
            "operations": ops,
        })

    # ── Ordres de fabrication ─────────────────────────────────
    ofs = []
    for of in parc.ordres_fabrication.values():
        ofs.append({
            "id": of.id,
            "produit": of.nom_produit,
            "gamme_id": of.gamme_id,
            "quantite": of.quantite_cible,
            "unite": of.unite,
            "taille_lot": of.taille_lot,
            "nb_lots": of.nb_lots,
            "urgence": of.urgence.name,
            "priorite_score": of.poids_priorite,
            "statut": of.statut.value,
            "client": of.client,
            "reference_commande": of.reference_commande,
            "avancement_pct": of.taux_avancement,
            "en_retard": of.en_retard,
            "date_lancement_souhaitee": (
                of.date_lancement_souhaitee.strftime("%d/%m/%Y %H:%M")
                if of.date_lancement_souhaitee else None
            ),
            "date_fin_souhaitee": (
                of.date_fin_souhaitee.strftime("%d/%m/%Y %H:%M")
                if of.date_fin_souhaitee else None
            ),
            "machines_forcees": {
                str(k): v for k, v in of.machines_forcees.items()
            },
            "machines_interdites": of.machines_interdites,
            "parallelisme_force": of.parallelisme_force,
            "notes": of.notes[:200] if of.notes else "",
        })

    # ── Aléas actifs ──────────────────────────────────────────
    aleas = []
    for alea in parc.registre_aleas.aleas_actifs():
        aleas.append({
            "id": alea.id,
            "machine_id": alea.machine_id,
            "type": alea.type_alea.value,
            "severite": alea.severite.name,
            "debut": alea.debut.strftime("%d/%m %H:%M"),
            "fin_estimee": alea.fin_estimee.strftime("%d/%m %H:%M"),
            "duree_estimee_min": alea.duree_estimee_min,
            "description": alea.description,
        })

    # ── Résumé du parc ────────────────────────────────────────
    etat = parc.etat_parc()

    return {
        "horodatage": now.strftime("%d/%m/%Y %H:%M"),
        "parc_nom": parc.nom,
        "resume": {
            "nb_machines": etat["nb_machines_total"],
            "machines_disponibles": etat["machines_par_statut"].get("disponible", 0),
            "machines_en_panne": etat["machines_par_statut"].get("en_panne", 0),
            "nb_of_total": etat["nb_of_total"],
            "of_a_planifier": len(parc.of_a_planifier()),
            "of_urgents": etat["nb_of_urgents"],
            "of_en_retard": etat["nb_of_en_retard"],
        },
        "machines": machines,
        "gammes": gammes,
        "ordres_fabrication": ofs,
        "aleas_actifs": aleas,
    }


def contexte_pour_llm(parc: "ParcIndustriel") -> str:
    """Retourne le contexte JSON formaté prêt pour le system prompt."""
    data = serialiser_parc(parc)
    return json.dumps(data, ensure_ascii=False, indent=2)
