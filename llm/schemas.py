"""
llm/schemas.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Schémas de données pour les réponses structurées du LLM.

Le LLM retourne TOUJOURS du JSON valide correspondant à l'un
de ces schémas. La validation est faite avant d'exécuter
quoi que ce soit sur le parc ou le solver.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Any


class TypeIntention(Enum):
    """Ce que l'utilisateur veut faire — détecté par le LLM."""
    CREER_OF            = "creer_of"
    MODIFIER_OF         = "modifier_of"
    DECLARER_PANNE      = "declarer_panne"
    RESOUDRE_PANNE      = "resoudre_panne"
    PLANIFIER_MAINTENANCE = "planifier_maintenance"
    LANCER_PLANNING     = "lancer_planning"
    CONSULTER_ETAT      = "consulter_etat"
    CONSULTER_PLANNING  = "consulter_planning"
    DEMANDE_EXPLICATION = "demande_explication"
    INCONNU             = "inconnu"


@dataclass
class ValidationResultat:
    """Résultat de validation d'une requête par le LLM."""
    valide: bool
    erreurs: list[str] = field(default_factory=list)        # Bloquants
    avertissements: list[str] = field(default_factory=list) # Non-bloquants
    suggestions: list[str] = field(default_factory=list)    # Propositions LLM


@dataclass
class ReponseIntention:
    """
    Réponse structurée du LLM après analyse du message utilisateur.
    Contient l'intention détectée + les paramètres extraits + la validation.
    """
    intention: TypeIntention
    confiance: float                    # 0.0 → 1.0
    message_utilisateur: str            # Reformulation pour l'opérateur
    validation: ValidationResultat

    # Paramètres spécifiques à l'intention (voir classes ci-dessous)
    params: Optional[dict] = None

    # Si l'action nécessite une confirmation humaine avant d'être exécutée
    necessite_confirmation: bool = False
    message_confirmation: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "ReponseIntention":
        """Désérialise depuis le JSON retourné par le LLM."""
        validation_data = data.get("validation", {})
        validation = ValidationResultat(
            valide=validation_data.get("valide", False),
            erreurs=validation_data.get("erreurs", []),
            avertissements=validation_data.get("avertissements", []),
            suggestions=validation_data.get("suggestions", []),
        )
        try:
            intention = TypeIntention(data.get("intention", "inconnu"))
        except ValueError:
            intention = TypeIntention.INCONNU

        return cls(
            intention=intention,
            confiance=float(data.get("confiance", 0.0)),
            message_utilisateur=data.get("message_utilisateur", ""),
            validation=validation,
            params=data.get("params"),
            necessite_confirmation=data.get("necessite_confirmation", False),
            message_confirmation=data.get("message_confirmation", ""),
        )

    def est_executable(self) -> bool:
        """Vrai si la réponse peut être exécutée sans erreur bloquante."""
        return (
            self.validation.valide
            and self.intention != TypeIntention.INCONNU
            and self.confiance >= 0.6
        )


# ══════════════════════════════════════════════════════════════
# SCHÉMAS JSON ATTENDUS DU LLM PAR INTENTION
# (documentés pour le system prompt)
# ══════════════════════════════════════════════════════════════

SCHEMA_CREER_OF = {
    "intention": "creer_of",
    "confiance": 0.95,
    "validation": {
        "valide": True,
        "erreurs": [],
        "avertissements": ["⚠️ Délai serré : 8h pour 3 opérations"],
        "suggestions": ["Activer parallelisme_force pour tenir le délai"]
    },
    "params": {
        "id": "OF-2026-042",                   # Généré si absent
        "nom_produit": "PIECE_A",
        "gamme_id": "GAM-A",                   # Déduit du produit si unique
        "quantite_cible": 240,
        "taille_lot": 60,
        "unite": "pièce",
        "urgence": "URGENT",                   # NORMAL/ELEVE/URGENT/CRITIQUE
        "client": "Airbus",
        "reference_commande": "CMD-001",
        "date_lancement_souhaitee": "06/03/2026 14:00",
        "date_fin_souhaitee": "08/03/2026 18:00",
        "parallelisme_force": False,
        "machines_forcees": {},
        "machines_interdites": [],
        "notes": ""
    },
    "message_utilisateur": "OF-2026-042 créé : 240 PIECE_A pour Airbus, deadline 08/03 18h. Délai serré détecté — je recommande d'activer le parallélisme.",
    "necessite_confirmation": False,
}

SCHEMA_DECLARER_PANNE = {
    "intention": "declarer_panne",
    "confiance": 0.98,
    "validation": {
        "valide": True,
        "erreurs": [],
        "avertissements": ["OF-003 (PSA) sera impacté — deadline dans 6h"],
        "suggestions": ["Affecter OF-003 sur FR-02 en secours"]
    },
    "params": {
        "machine_id": "FR-01",
        "duree_estimee_min": 180,              # En minutes
        "severite": "MAJEURE",                 # MINEURE/MODEREE/MAJEURE/CRITIQUE
        "description": "Broche cassée",
        "of_ids_a_resuspendre": ["OF-003"]     # OF à marquer suspendu
    },
    "message_utilisateur": "Panne FR-01 enregistrée (3h estimées). OF-003 PSA impacté — recalcul du planning en cours.",
    "necessite_confirmation": False,
}

SCHEMA_RESOUDRE_PANNE = {
    "intention": "resoudre_panne",
    "confiance": 0.99,
    "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
    "params": {
        "machine_id": "FR-01",
        "notes_resolution": "Joint hydraulique remplacé",
    },
    "message_utilisateur": "FR-01 de nouveau disponible. Recalcul du planning recommandé.",
    "necessite_confirmation": False,
}

SCHEMA_LANCER_PLANNING = {
    "intention": "lancer_planning",
    "confiance": 0.97,
    "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
    "params": {
        "horizon_heures": 72,
        "of_ids": None,                         # None = tous les OF en attente
        "forcer_recalcul_complet": False,
    },
    "message_utilisateur": "Lancement de l'ordonnancement sur 72h pour 3 OF en attente.",
    "necessite_confirmation": False,
}

# Schéma pour les questions / consultations (pas d'action sur le parc)
SCHEMA_CONSULTATION = {
    "intention": "consulter_etat",
    "confiance": 0.99,
    "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
    "params": {"filtre": "all"},
    "message_utilisateur": "Voici l'état actuel du parc...",
    "necessite_confirmation": False,
}
