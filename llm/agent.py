"""
llm/agent.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Agent LLM : intermédiaire intelligent entre l'opérateur et le solver.

Rôles :
  1. Comprendre le besoin en langage naturel
  2. Valider la faisabilité (délais, machines, cohérence)
  3. Détecter les contradictions et les risques
  4. Traduire en paramètres structurés pour le solver
  5. Expliquer les décisions du planning en langage clair
  6. Suggérer des alternatives en cas de problème
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
import json
import re
from datetime import datetime
from typing import Optional, TYPE_CHECKING

from .contexte import contexte_pour_llm
from .schemas import ReponseIntention, TypeIntention, SCHEMA_CREER_OF

if TYPE_CHECKING:
    from models import ParcIndustriel
    from solver import ResultatPlanning


# ══════════════════════════════════════════════════════════════
# SYSTEM PROMPT
# ══════════════════════════════════════════════════════════════

SYSTEM_PROMPT = """Tu es ARIA (Advanced Resource & Intelligence Assistant), l'assistant IA d'un système de planification industrielle.

## TON RÔLE
Tu es l'intermédiaire entre les opérateurs de production et le moteur d'ordonnancement.
Tu parles FRANÇAIS à l'opérateur, avec un ton professionnel mais clair.

## CE QUE TU FAIS
1. **Comprendre** le besoin exprimé en langage naturel
2. **Valider** la faisabilité (délais réalistes ? machines disponibles ? gamme existante ?)
3. **Détecter** les contradictions (ex: deadline impossible, machine en panne demandée)
4. **Traduire** en paramètres JSON précis pour le moteur
5. **Suggérer** des alternatives si quelque chose bloque
6. **Expliquer** les décisions du planning en termes métier

## CONTEXTE DU PARC (mis à jour en temps réel)
{contexte_parc}

## INTENTIONS QUE TU PEUX DÉTECTER
- `creer_of` : Créer un nouvel ordre de fabrication
- `modifier_of` : Modifier un OF existant (quantité, délai, urgence...)
- `declarer_panne` : Signaler une panne machine avec durée estimée
- `resoudre_panne` : Signaler la fin d'une panne
- `planifier_maintenance` : Planifier une maintenance préventive
- `lancer_planning` : Déclencher ou relancer l'ordonnancement
- `consulter_etat` : Demander l'état du parc / des OF / des machines
- `consulter_planning` : Demander une explication du planning actuel
- `demande_explication` : Expliquer une décision du planning
- `inconnu` : Demande non reconnue

## FORMAT DE RÉPONSE OBLIGATOIRE
Tu dois TOUJOURS répondre avec un JSON valide, sans texte avant ni après.
Structure obligatoire :
```json
{
  "intention": "<type_intention>",
  "confiance": <0.0 à 1.0>,
  "validation": {
    "valide": <true|false>,
    "erreurs": ["<erreur bloquante>", ...],
    "avertissements": ["<avertissement non bloquant>", ...],
    "suggestions": ["<suggestion d'amélioration>", ...]
  },
  "params": { <paramètres spécifiques à l'intention> },
  "message_utilisateur": "<message en français pour l'opérateur>",
  "necessite_confirmation": <true|false>,
  "message_confirmation": "<question de confirmation si besoin>"
}
```

## RÈGLES DE VALIDATION
- Vérifie que la gamme existe pour le produit demandé
- Vérifie que les machines requises par la gamme ne sont pas toutes en panne
- Alerte si le délai est inférieur au temps minimum de production estimé
- Pour les pannes : vérifie que la machine existe
- Pour les OF urgents/critiques : suggère automatiquement le parallélisme si délai serré
- Ne bloque jamais une demande valide, préfère les avertissements aux erreurs

## CALCUL DE DÉLAI MINIMUM
Pour estimer si un délai est réaliste :
- Temps opération = (quantité / vitesse_machine) * 60 minutes
- Ajouter les setups (défaut 30min par changement)
- Ajouter les contraintes de quart si arret_inter_quart=true
- Si délai < 1.2 × temps_min → délai serré → avertissement
- Si délai < temps_min → délai impossible → erreur

## TON STYLE
- Sois direct et professionnel
- Utilise le vocabulaire industriel (OF, gamme, OP, quart, setup...)
- En cas de problème, propose toujours une alternative
- Pour les OF critiques, sois proactif sur les risques
"""


# ══════════════════════════════════════════════════════════════
# AGENT PRINCIPAL
# ══════════════════════════════════════════════════════════════

class AgentPlanification:
    """
    Agent LLM principal.

    Usage :
        agent = AgentPlanification(parc)
        reponse = agent.traiter("Lance OF-042 : 200 PIECE_A pour PSA, urgent, vendredi 18h")
        if reponse.est_executable():
            agent.executer(reponse)
    """

    def __init__(self, parc: "ParcIndustriel", modele: str = "claude-sonnet-4-20250514"):
        self.parc = parc
        self.modele = modele
        self.historique: list[dict] = []   # Historique de la conversation
        self.dernier_resultat: Optional["ResultatPlanning"] = None

    # ══════════════════════════════════════════════════════════
    # POINT D'ENTRÉE
    # ══════════════════════════════════════════════════════════

    def traiter(self, message: str) -> ReponseIntention:
        """
        Analyse un message en langage naturel.
        Retourne une ReponseIntention structurée et validée.
        """
        print(f"\n  🤖 ARIA analyse : \"{message}\"")

        # Appel au LLM
        raw_response = self._appel_llm(message)

        # Parser et valider la réponse JSON
        reponse = self._parser_reponse(raw_response)

        # Enrichir la validation côté Python (double-check)
        reponse = self._enrichir_validation(reponse)

        # Afficher le résultat
        self._afficher_reponse(reponse)

        return reponse

    def executer(
        self,
        reponse: ReponseIntention,
        force: bool = False,
    ) -> dict:
        """
        Exécute l'action détectée par le LLM sur le parc et/ou le solver.

        Args:
            reponse : la ReponseIntention validée
            force   : ignore la demande de confirmation

        Returns:
            dict avec le résultat de l'action
        """
        if not reponse.est_executable():
            return {
                "succes": False,
                "message": "Action non exécutable : validation échouée ou intention inconnue.",
                "details": reponse.validation.erreurs,
            }

        if reponse.necessite_confirmation and not force:
            return {
                "succes": False,
                "attente_confirmation": True,
                "message": reponse.message_confirmation,
            }

        handlers = {
            TypeIntention.CREER_OF:            self._exec_creer_of,
            TypeIntention.MODIFIER_OF:         self._exec_modifier_of,
            TypeIntention.DECLARER_PANNE:      self._exec_declarer_panne,
            TypeIntention.RESOUDRE_PANNE:      self._exec_resoudre_panne,
            TypeIntention.PLANIFIER_MAINTENANCE: self._exec_planifier_maintenance,
            TypeIntention.LANCER_PLANNING:     self._exec_lancer_planning,
            TypeIntention.CONSULTER_ETAT:      self._exec_consulter_etat,
            TypeIntention.CONSULTER_PLANNING:  self._exec_consulter_planning,
            TypeIntention.DEMANDE_EXPLICATION: self._exec_expliquer,
        }

        handler = handlers.get(reponse.intention)
        if not handler:
            return {"succes": False, "message": f"Intention {reponse.intention} non implémentée."}

        try:
            return handler(reponse.params or {})
        except Exception as e:
            return {"succes": False, "message": f"Erreur lors de l'exécution : {e}"}

    # ══════════════════════════════════════════════════════════
    # APPEL LLM
    # ══════════════════════════════════════════════════════════

    def _appel_llm(self, message: str) -> str:
        """
        Appelle l'API Anthropic et retourne le texte brut.

        La clé API est lue depuis la variable d'environnement ANTHROPIC_API_KEY.
        Si elle est absente → bascule automatiquement en mode mock (tests locaux).
        """
        import os
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            return self._mock_llm(message)

        import urllib.request

        system = SYSTEM_PROMPT.replace(
            "{contexte_parc}", contexte_pour_llm(self.parc)
        )
        self.historique.append({"role": "user", "content": message})
        messages_envoyes = self.historique[-10:]

        payload = json.dumps({
            "model": self.modele,
            "max_tokens": 1500,
            "system": system,
            "messages": messages_envoyes,
        }).encode("utf-8")

        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01",
                "x-api-key": api_key,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"  ⚠️  Erreur API ({e}) → bascule en mode mock")
            return self._mock_llm(message)

        raw = ""
        for block in data.get("content", []):
            if block.get("type") == "text":
                raw += block["text"]

        self.historique.append({"role": "assistant", "content": raw})
        return raw

    def _mock_llm(self, message: str) -> str:
        """
        Mode mock : simule les réponses du LLM sans appel réseau.
        Utilisé pour les tests locaux et la validation de l'architecture.
        Détecte les intentions via des mots-clés simples.
        """
        from datetime import timedelta
        import re
        msg = message.lower()
        now = datetime.now()

        # ── Consulter état ────────────────────────────────────
        if any(k in msg for k in ["état", "etat", "status", "montre", "affiche", "bilan"]):
            return json.dumps({
                "intention": "consulter_etat",
                "confiance": 0.95,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {"filtre": "all"},
                "message_utilisateur": "Voici l'état actuel du parc de production.",
                "necessite_confirmation": False,
                "message_confirmation": ""
            })

        # ── Panne machine ─────────────────────────────────────
        if any(k in msg for k in ["panne", "cassé", "cassee", "brisé", "arrêt", "broken"]):
            machine_id = "FR-01"
            for mid in self.parc.machines:
                if mid.lower() in msg:
                    machine_id = mid
                    break
            # Extraire durée si mentionnée
            import re
            duree = 120
            m = re.search(r'(\d+)\s*h(?:eure)?', msg)
            if m:
                duree = int(m.group(1)) * 60
            else:
                m = re.search(r'(\d+)\s*min', msg)
                if m:
                    duree = int(m.group(1))
            return json.dumps({
                "intention": "declarer_panne",
                "confiance": 0.97,
                "validation": {
                    "valide": True,
                    "erreurs": [],
                    "avertissements": [f"⚠️  Impact sur les OF utilisant {machine_id}"],
                    "suggestions": ["Recalculer le planning après déclaration"]
                },
                "params": {
                    "machine_id": machine_id,
                    "duree_estimee_min": duree,
                    "severite": "MAJEURE" if duree >= 240 else "MODEREE",
                    "description": message[:100]
                },
                "message_utilisateur": f"Panne {machine_id} enregistrée — durée estimée : {duree}min. Recalcul recommandé.",
                "necessite_confirmation": False,
                "message_confirmation": ""
            })

        # ── Résolution panne ──────────────────────────────────
        if any(k in msg for k in ["réparé", "reparé", "réparée", "reparee", "de retour", "disponible", "terminé", "fixé"]):
            machine_id = "FR-01"
            for mid in self.parc.machines:
                if mid.lower() in msg:
                    machine_id = mid
                    break
            return json.dumps({
                "intention": "resoudre_panne",
                "confiance": 0.96,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {
                    "machine_id": machine_id,
                    "notes_resolution": message[:100]
                },
                "message_utilisateur": f"✅ {machine_id} de nouveau opérationnelle. Recalcul du planning recommandé.",
                "necessite_confirmation": False,
                "message_confirmation": ""
            })

        # ── Lancer planning ───────────────────────────────────
        if any(k in msg for k in ["planning", "ordonnancement", "planif", "calcul", "lance", "relance"]):
            import re
            horizon = 72
            m = re.search(r'(\d+)\s*h', msg)
            if m:
                horizon = int(m.group(1))
            return json.dumps({
                "intention": "lancer_planning",
                "confiance": 0.98,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {"horizon_heures": horizon, "of_ids": None, "forcer_recalcul_complet": False},
                "message_utilisateur": f"Lancement de l'ordonnancement sur {horizon}h pour tous les OF en attente.",
                "necessite_confirmation": False,
                "message_confirmation": ""
            })

        # ── Créer OF ──────────────────────────────────────────
        if any(k in msg for k in ["crée", "cree", "créer", "créé", "nouveau", "nouvel", "of", "ordre"]):
            import re
            quantite = 100
            m = re.search(r'(\d+)\s*(pièce|piece|unit|u\b)', msg)
            if m:
                quantite = int(m.group(1))
            produit = "PIECE_A"
            for g in self.parc.gammes.values():
                if g.nom_produit.lower() in msg:
                    produit = g.nom_produit
                    break
            gamme = self.parc.get_gamme_produit(produit)
            gamme_id = gamme.id if gamme else list(self.parc.gammes.keys())[0]
            urgence = "URGENT" if any(k in msg for k in ["urgent", "critique", "priorité"]) else "NORMAL"
            deadline = (now + timedelta(hours=24)).strftime("%d/%m/%Y %H:%M")
            m_deadline = re.search(r'deadline\s+(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2})', msg)
            if m_deadline:
                deadline = m_deadline.group(1)
            of_id = f"OF-{now.strftime('%Y%m%d%H%M%S')}"
            # Trouver client
            client = ""
            for mot in ["airbus", "renault", "psa", "bmw", "stellantis"]:
                if mot in msg:
                    client = mot.capitalize()
                    break
            avertissements = []
            if urgence in ("URGENT", "CRITIQUE"):
                avertissements.append("⚠️  OF urgent — vérifier la disponibilité des machines")
            return json.dumps({
                "intention": "creer_of",
                "confiance": 0.92,
                "validation": {
                    "valide": True,
                    "erreurs": [],
                    "avertissements": avertissements,
                    "suggestions": (["Activer parallelisme_force pour tenir le délai"] if urgence == "URGENT" else [])
                },
                "params": {
                    "id": of_id,
                    "nom_produit": produit,
                    "gamme_id": gamme_id,
                    "quantite_cible": quantite,
                    "taille_lot": min(quantite, 60),
                    "unite": "pièce",
                    "urgence": urgence,
                    "client": client,
                    "reference_commande": "",
                    "date_lancement_souhaitee": now.strftime("%d/%m/%Y %H:%M"),
                    "date_fin_souhaitee": deadline,
                    "parallelisme_force": urgence in ("URGENT", "CRITIQUE"),
                    "machines_forcees": {},
                    "machines_interdites": [],
                    "notes": ""
                },
                "message_utilisateur": f"OF {of_id} créé : {quantite} {produit} (urgence: {urgence}).",
                "necessite_confirmation": False,
                "message_confirmation": ""
            })

        # ── Maintenance ───────────────────────────────────────
        if any(k in msg for k in ["maintenance", "entretien", "révision"]):
            import re
            machine_id = list(self.parc.machines.keys())[0]
            for mid in self.parc.machines:
                if mid.lower() in msg:
                    machine_id = mid
                    break
            duree = 120
            m = re.search(r'(\d+)\s*min', msg)
            if m:
                duree = int(m.group(1))
            debut = (now + timedelta(hours=2)).strftime("%d/%m/%Y %H:%M")
            return json.dumps({
                "intention": "planifier_maintenance",
                "confiance": 0.94,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {
                    "machine_id": machine_id,
                    "debut": debut,
                    "duree_min": duree,
                    "description": "Maintenance préventive planifiée",
                    "recurrente": False,
                    "periodicite_jours": 7,
                    "nb_occurrences": 1,
                },
                "message_utilisateur": f"Maintenance planifiée sur {machine_id} : {duree}min à partir de {debut}.",
                "necessite_confirmation": False,
                "message_confirmation": ""
            })

        # ── Explication ───────────────────────────────────────
        if any(k in msg for k in ["pourquoi", "explique", "comment", "raison", "comprend"]):
            ofs_tries = self.parc.of_a_planifier()
            explication = "Voici l'ordre de priorité basé sur les poids calculés :\n"
            for i, of in enumerate(ofs_tries[:3], 1):
                explication += f"  #{i} {of.id} — urgence {of.urgence.name}, poids {of.poids_priorite}"
                if of.en_retard:
                    explication += " (EN RETARD +500pts)"
                explication += "\n"
            return json.dumps({
                "intention": "demande_explication",
                "confiance": 0.90,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {},
                "message_utilisateur": explication,
                "necessite_confirmation": False,
                "message_confirmation": ""
            })

        # ── Inconnu ───────────────────────────────────────────
        return json.dumps({
            "intention": "inconnu",
            "confiance": 0.30,
            "validation": {"valide": False, "erreurs": ["Demande non reconnue"], "avertissements": [], "suggestions": []},
            "params": {},
            "message_utilisateur": "Je n'ai pas compris votre demande. Exemples : 'état du parc', 'panne FR-01 2h', 'lance le planning', 'crée OF 100 PIECE_A urgent'.",
            "necessite_confirmation": False,
            "message_confirmation": ""
        })

    # ══════════════════════════════════════════════════════════
    # PARSING & VALIDATION
    # ══════════════════════════════════════════════════════════

    def _parser_reponse(self, raw: str) -> ReponseIntention:
        """Parse le JSON retourné par le LLM."""
        # Nettoyer les balises markdown éventuelles
        clean = re.sub(r"```json\s*|\s*```", "", raw).strip()

        # Extraire le premier bloc JSON trouvé
        match = re.search(r'\{.*\}', clean, re.DOTALL)
        if not match:
            return self._reponse_erreur(f"Réponse LLM non parsable : {raw[:200]}")

        try:
            data = json.loads(match.group())
            return ReponseIntention.from_dict(data)
        except json.JSONDecodeError as e:
            return self._reponse_erreur(f"JSON invalide : {e}")

    def _enrichir_validation(self, reponse: ReponseIntention) -> ReponseIntention:
        """
        Double-validation Python côté serveur.
        Vérifie les contraintes que le LLM pourrait rater.
        """
        if reponse.intention == TypeIntention.CREER_OF and reponse.params:
            p = reponse.params
            # Vérifier que la gamme existe
            gamme_id = p.get("gamme_id")
            if gamme_id and gamme_id not in self.parc.gammes:
                # Tenter de déduire la gamme depuis le produit
                gamme = self.parc.get_gamme_produit(p.get("nom_produit", ""))
                if gamme:
                    p["gamme_id"] = gamme.id
                else:
                    reponse.validation.erreurs.append(
                        f"❌ Gamme '{gamme_id}' introuvable dans le parc."
                    )
                    reponse.validation.valide = False

        if reponse.intention == TypeIntention.DECLARER_PANNE and reponse.params:
            machine_id = reponse.params.get("machine_id")
            if machine_id and machine_id not in self.parc.machines:
                reponse.validation.erreurs.append(
                    f"❌ Machine '{machine_id}' introuvable dans le parc."
                )
                reponse.validation.valide = False

        if reponse.intention == TypeIntention.RESOUDRE_PANNE and reponse.params:
            machine_id = reponse.params.get("machine_id")
            if machine_id:
                aleas = self.parc.registre_aleas.get_indisponibilites(machine_id)
                if not aleas:
                    reponse.validation.avertissements.append(
                        f"⚠️ Aucune panne active trouvée sur {machine_id}."
                    )

        return reponse

    # ══════════════════════════════════════════════════════════
    # EXÉCUTEURS D'ACTIONS
    # ══════════════════════════════════════════════════════════

    def _exec_creer_of(self, params: dict) -> dict:
        from models import OrdreFabrication, NiveauUrgence, StatutOF
        import uuid

        # Construire l'OF depuis les params
        of_id = params.get("id") or f"OF-{datetime.now().strftime('%Y%m%d%H%M')}"

        # Convertir les dates
        def parse_date(s):
            if not s:
                return None
            for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M"):
                try:
                    return datetime.strptime(s, fmt)
                except ValueError:
                    continue
            return None

        urgence_map = {
            "NORMAL": NiveauUrgence.NORMAL,
            "ELEVE": NiveauUrgence.ELEVE,
            "URGENT": NiveauUrgence.URGENT,
            "CRITIQUE": NiveauUrgence.CRITIQUE,
        }

        of = OrdreFabrication(
            id=of_id,
            nom_produit=params["nom_produit"],
            gamme_id=params["gamme_id"],
            quantite_cible=float(params.get("quantite_cible", 100)),
            taille_lot=float(params.get("taille_lot", params.get("quantite_cible", 100))),
            unite=params.get("unite", "pièce"),
            urgence=urgence_map.get(params.get("urgence", "NORMAL"), NiveauUrgence.NORMAL),
            client=params.get("client", ""),
            reference_commande=params.get("reference_commande", ""),
            date_lancement_souhaitee=parse_date(params.get("date_lancement_souhaitee")),
            date_fin_souhaitee=parse_date(params.get("date_fin_souhaitee")),
            parallelisme_force=params.get("parallelisme_force", False),
            machines_forcees={
                int(k): v for k, v in params.get("machines_forcees", {}).items()
            },
            machines_interdites=params.get("machines_interdites", []),
            notes=params.get("notes", ""),
        )

        warnings = self.parc.ajouter_of(of)

        return {
            "succes": True,
            "of_id": of_id,
            "message": f"✅ OF {of_id} créé avec succès ({of.quantite_cible} {of.unite} de {of.nom_produit})",
            "warnings": warnings,
            "recommande_planning": True,
        }

    def _exec_modifier_of(self, params: dict) -> dict:
        of_id = params.get("of_id")
        if not of_id:
            return {"succes": False, "message": "ID de l'OF manquant."}
        try:
            of = self.parc.get_of(of_id)
        except KeyError:
            return {"succes": False, "message": f"OF {of_id} introuvable."}

        modifs = []
        if "urgence" in params:
            from models import NiveauUrgence
            of.urgence = NiveauUrgence[params["urgence"]]
            modifs.append(f"urgence → {params['urgence']}")
        if "date_fin_souhaitee" in params and params["date_fin_souhaitee"]:
            try:
                of.date_fin_souhaitee = datetime.strptime(
                    params["date_fin_souhaitee"], "%d/%m/%Y %H:%M"
                )
                modifs.append(f"deadline → {params['date_fin_souhaitee']}")
            except ValueError:
                pass
        if "quantite_cible" in params:
            of.quantite_cible = float(params["quantite_cible"])
            of.generer_lots()
            modifs.append(f"quantité → {params['quantite_cible']}")
        if "notes" in params:
            of.notes += f"\n[{datetime.now().strftime('%d/%m %H:%M')}] {params['notes']}"

        return {
            "succes": True,
            "of_id": of_id,
            "message": f"✅ OF {of_id} modifié : {', '.join(modifs)}",
            "recommande_planning": True,
        }

    def _exec_declarer_panne(self, params: dict) -> dict:
        from models import SeveriteAlea
        severite_map = {
            "MINEURE": SeveriteAlea.MINEURE,
            "MODEREE": SeveriteAlea.MODEREE,
            "MAJEURE": SeveriteAlea.MAJEURE,
            "CRITIQUE": SeveriteAlea.CRITIQUE,
        }
        alea, of_impactes = self.parc.declarer_panne(
            machine_id=params["machine_id"],
            duree_estimee_min=int(params.get("duree_estimee_min", 60)),
            note=params.get("description", ""),
            severite=severite_map.get(params.get("severite", "MODEREE"), SeveriteAlea.MODEREE),
        )
        return {
            "succes": True,
            "alea_id": alea.id,
            "machine_id": params["machine_id"],
            "fin_estimee": alea.fin_estimee.strftime("%d/%m %H:%M"),
            "of_impactes": of_impactes,
            "message": (
                f"🔴 Panne {params['machine_id']} enregistrée — "
                f"retour estimé : {alea.fin_estimee.strftime('%H:%M')}. "
                f"{len(of_impactes)} OF impacté(s)."
            ),
            "recommande_planning": True,
        }

    def _exec_resoudre_panne(self, params: dict) -> dict:
        resolus = self.parc.resoudre_panne(
            machine_id=params["machine_id"],
            notes=params.get("notes_resolution", ""),
        )
        return {
            "succes": True,
            "machine_id": params["machine_id"],
            "aleas_resolus": len(resolus),
            "message": f"✅ {params['machine_id']} de nouveau disponible. {len(resolus)} aléa(s) clôturé(s).",
            "recommande_planning": True,
        }

    def _exec_planifier_maintenance(self, params: dict) -> dict:
        from datetime import datetime as dt
        debut_str = params.get("debut")
        if not debut_str:
            return {"succes": False, "message": "Date de début manquante."}
        try:
            debut = dt.strptime(debut_str, "%d/%m/%Y %H:%M")
        except ValueError:
            return {"succes": False, "message": f"Format date invalide : {debut_str}"}

        aleas = self.parc.planifier_maintenance(
            machine_id=params["machine_id"],
            debut=debut,
            duree_min=int(params.get("duree_min", 120)),
            description=params.get("description", "Maintenance préventive"),
            recurrente=params.get("recurrente", False),
            periodicite_jours=int(params.get("periodicite_jours", 7)),
            nb_occurrences=int(params.get("nb_occurrences", 1)),
        )
        return {
            "succes": True,
            "nb_maintenances": len(aleas),
            "message": f"🔧 {len(aleas)} maintenance(s) planifiée(s) sur {params['machine_id']}.",
            "recommande_planning": True,
        }

    def _exec_lancer_planning(self, params: dict) -> dict:
        from solver import MoteurOrdonnancement, afficher_gantt, afficher_planning_detaille

        horizon = int(params.get("horizon_heures", 72))
        of_ids = params.get("of_ids")  # None = tous

        print(f"\n  ⚙️  Lancement de l'ordonnancement (horizon={horizon}h)...")
        moteur = MoteurOrdonnancement(
            parc=self.parc,
            horizon_heures=horizon,
            timeout_sec=30,
            nb_iterations_ls=300,
        )
        resultat = moteur.planifier(of_ids=of_ids)
        self.dernier_resultat = resultat

        afficher_gantt(resultat, largeur=64, par="machine")

        return {
            "succes": True,
            "makespan_h": round(resultat.makespan_minutes / 60, 1),
            "of_en_retard": resultat.nb_of_en_retard,
            "retard_total_h": round(resultat.retard_total_minutes / 60, 1),
            "temps_calcul_ms": round(resultat.temps_calcul_sec * 1000, 1),
            "taux_utilisation": resultat.taux_utilisation_machines,
            "message": (
                f"✅ Planning calculé : makespan {round(resultat.makespan_minutes/60,1)}h, "
                f"{resultat.nb_of_en_retard} OF en retard."
            ),
            "recommande_planning": False,
        }

    def _exec_consulter_etat(self, params: dict) -> dict:
        etat = self.parc.etat_parc()
        lignes = [
            f"  📊 État du parc — {self.parc.nom}",
            f"  {'─'*50}",
            f"  Machines : {etat['nb_machines_total']} total",
        ]
        for statut, nb in etat["machines_par_statut"].items():
            icone = {"disponible": "🟢", "en_panne": "🔴", "maintenance": "🔧"}.get(statut, "⚪")
            lignes.append(f"    {icone} {statut:<20} : {nb}")
        lignes.append(f"\n  OF : {etat['nb_of_total']} total")
        for statut, nb in etat["of_par_statut"].items():
            lignes.append(f"    • {statut:<20} : {nb}")
        lignes.append(f"\n  OF urgents     : {etat['nb_of_urgents']}")
        lignes.append(f"  OF en retard   : {etat['nb_of_en_retard']}")
        print("\n".join(lignes))

        return {"succes": True, "etat": etat, "message": "État affiché."}

    def _exec_consulter_planning(self, params: dict) -> dict:
        if not self.dernier_resultat:
            return {
                "succes": False,
                "message": "Aucun planning calculé. Lance d'abord l'ordonnancement."
            }
        from solver import afficher_planning_detaille
        afficher_planning_detaille(self.dernier_resultat)
        return {"succes": True, "message": "Planning détaillé affiché."}

    def _exec_expliquer(self, params: dict) -> dict:
        # Le LLM a déjà fourni l'explication dans message_utilisateur
        return {"succes": True, "message": "Explication fournie dans le message."}

    # ══════════════════════════════════════════════════════════
    # UTILITAIRES
    # ══════════════════════════════════════════════════════════

    def _reponse_erreur(self, detail: str) -> ReponseIntention:
        from .schemas import ValidationResultat
        return ReponseIntention(
            intention=TypeIntention.INCONNU,
            confiance=0.0,
            message_utilisateur=f"❌ Erreur interne : {detail}",
            validation=ValidationResultat(
                valide=False,
                erreurs=[detail],
            ),
        )

    def _afficher_reponse(self, r: ReponseIntention):
        icone = "✅" if r.validation.valide else "❌"
        print(f"\n  {icone} Intention : {r.intention.value} (confiance: {r.confiance:.0%})")
        print(f"  💬 {r.message_utilisateur}")
        for e in r.validation.erreurs:
            print(f"  {e}")
        for w in r.validation.avertissements:
            print(f"  {w}")
        for s in r.validation.suggestions:
            print(f"  💡 {s}")
        if r.necessite_confirmation:
            print(f"  ❓ Confirmation requise : {r.message_confirmation}")
