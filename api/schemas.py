"""
api/schemas.py
Schémas Pydantic pour la validation des requêtes et la sérialisation des réponses.
"""

from __future__ import annotations
from datetime import datetime
from typing import Optional, Any
from pydantic import BaseModel, Field


# ══════════════════════════════════════════════════════════════
# OF
# ══════════════════════════════════════════════════════════════

class OFCreate(BaseModel):
    """Corps de requête pour créer un OF."""
    id:                       Optional[str]      = None
    nom_produit:              str
    gamme_id:                 str
    quantite_cible:           float              = Field(..., gt=0)
    taille_lot:               Optional[float]    = None
    unite:                    str                = "unité"
    urgence:                  str                = "NORMAL"   # NORMAL | ELEVE | URGENT | CRITIQUE
    client:                   str                = ""
    reference_commande:       str                = ""
    date_lancement_souhaitee: Optional[datetime] = None
    date_fin_souhaitee:       Optional[datetime] = None
    parallelisme_force:       bool               = False
    machines_forcees:         dict[str, str]     = {}
    machines_interdites:      list[str]          = []
    notes:                    str                = ""


class OFUpdate(BaseModel):
    """Corps de requête pour modifier un OF existant."""
    quantite_cible:      Optional[float]    = None
    urgence:             Optional[str]      = None
    date_fin_souhaitee:  Optional[datetime] = None
    parallelisme_force:  Optional[bool]     = None
    notes:               Optional[str]      = None


class OFResponse(BaseModel):
    """Réponse sérialisée d'un OF."""
    id:                       str
    nom_produit:              str
    gamme_id:                 str
    quantite_cible:           float
    taille_lot:               float
    nb_lots:                  int
    urgence:                  str
    statut:                   str
    client:                   str
    reference_commande:       str
    date_lancement_souhaitee: Optional[datetime]
    date_fin_souhaitee:       Optional[datetime]
    parallelisme_force:       bool
    en_retard:                bool
    poids_priorite:           int
    taux_avancement:          float
    notes:                    str


# ══════════════════════════════════════════════════════════════
# MACHINES
# ══════════════════════════════════════════════════════════════

class MachineResponse(BaseModel):
    id:               str
    nom:              str
    type_machine:     str
    vitesse_u_par_h:  float
    statut:           str
    disponible:       bool
    quarts_autorises: list[str]
    arret_inter_quart: bool
    setup_defaut_min:  int


class MachineCreate(BaseModel):
    """Créer une nouvelle machine."""
    id:                str
    nom:               str
    type_machine:      str   = "autre"
    vitesse_production: float = Field(..., gt=0)
    quarts_autorises:  list[str] = ["MATIN", "APREM", "NUIT"]
    arret_inter_quart: bool  = False
    setup_defaut_min:  int   = 30

class MachineUpdate(BaseModel):
    """Seuls ces champs sont modifiables via l'API."""
    nom:                Optional[str]        = None
    type_machine:       Optional[str]        = None
    vitesse_production: Optional[float]      = None
    quarts_autorises:   Optional[list[str]]  = None
    arret_inter_quart:  Optional[bool]       = None
    setup_defaut_min:   Optional[int]        = None
    notes:              Optional[str]        = None


# ══════════════════════════════════════════════════════════════
# GAMMES
# ══════════════════════════════════════════════════════════════

class OperationCreate(BaseModel):
    numero:                int
    nom:                   str
    type_op:               str   = "autre"
    machines_compatibles:  list[str]
    temps_unitaire_base_min: float = 0.0
    parallelisme_autorise: bool   = False
    bloquante:             bool   = True

class GammeCreate(BaseModel):
    id:          str
    nom_produit: str
    version:     str           = "1.0"
    operations:  list[OperationCreate] = []

class GammeUpdate(BaseModel):
    nom_produit: Optional[str]                  = None
    version:     Optional[str]                  = None
    operations:  Optional[list[OperationCreate]] = None


# ══════════════════════════════════════════════════════════════
# PLANNING
# ══════════════════════════════════════════════════════════════

class PlanningRequest(BaseModel):
    solver:          str   = "heuristique"   # "heuristique" | "cpsat"
    horizon_heures:  int   = 0               # 0 = auto-calculé
    of_ids:          Optional[list[str]] = None  # None = tous
    timeout_sec:     int   = 60
    iterations_ls:   int   = 500


class TacheResponse(BaseModel):
    id:               str
    of_id:            str
    machine:          Optional[str]
    numero_operation: int
    nom_operation:    str
    debut:            Optional[datetime]
    fin:              Optional[datetime]
    setup_fin:        Optional[datetime]
    duree_min:        int
    setup_min:        int
    deadline:         Optional[datetime]
    en_retard:        bool
    planifiee:        bool


class PlanningResponse(BaseModel):
    makespan_h:         float
    of_en_retard:       int
    retard_total_h:     float
    temps_calcul_ms:    float
    strategie:          str
    nb_taches_total:    int
    nb_taches_planifiees: int
    nb_taches_non_planifiees: int
    taux_utilisation:   dict[str, float]
    warnings:           list[str]


class GanttResponse(BaseModel):
    """Données brutes pour construire le Gantt côté frontend."""
    t_min:     datetime
    t_max:     datetime
    machines:  list[str]
    taches:    list[TacheResponse]
    non_planifiees: list[TacheResponse]
    of_ids:    list[str]
    palette:   dict[str, str]   # {of_id: couleur_hex}
    taux_utilisation: dict[str, float]


# ══════════════════════════════════════════════════════════════
# ALÉAS
# ══════════════════════════════════════════════════════════════

class PanneRequest(BaseModel):
    machine_id:         str
    duree_estimee_min:  int   = Field(..., gt=0)
    severite:           str   = "MODEREE"   # MINEURE | MODEREE | MAJEURE | CRITIQUE
    description:        str   = ""
    debut:              Optional[datetime] = None  # None = maintenant


class MaintenanceRequest(BaseModel):
    machine_id:         str
    debut:              datetime
    duree_min:          int    = Field(..., gt=0)
    description:        str    = "Maintenance préventive"
    recurrente:         bool   = False
    periodicite_jours:  int    = 7
    nb_occurrences:     int    = 1


class AleaResponse(BaseModel):
    id:                str
    machine_id:        str
    type_alea:         str
    severite:          str
    debut:             datetime
    fin_estimee:       datetime
    duree_estimee_min: int
    description:       str
    resolu:            bool


# ══════════════════════════════════════════════════════════════
# ARIA
# ══════════════════════════════════════════════════════════════

class AriaMessageRequest(BaseModel):
    message:          str
    auto_executer:    bool = True   # exécuter l'action si valide


class AriaMessageResponse(BaseModel):
    intention:             str
    confiance:             float
    valide:                bool
    message_utilisateur:   str
    erreurs:               list[str]
    avertissements:        list[str]
    suggestions:           list[str]
    necessite_confirmation: bool
    message_confirmation:  str
    action_executee:       bool
    resultat_action:       Optional[dict]
