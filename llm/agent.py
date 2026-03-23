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
    # APPEL LLM ANTRHOPIC (ancienne version, à garder pour tests locaux sans clé API)
    # ══════════════════════════════════════════════════════════

    def _appel_llm_old(self, message: str) -> str:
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

    # ══════════════════════════════════════════════════════════
    # APPEL LLM GROQ (version actuelle, utilisée en production)
    # ══════════════════════════════════════════════════════════
    
    def _appel_llm(self, message: str) -> str:
        """
        Appelle l'API Groq et retourne le texte brut.

        La clé API est lue depuis la variable d'environnement GROQ_API_KEY.
        Si elle est absente → bascule automatiquement en mode mock.
        """
        import os
        import json
        import urllib.request

        api_key = os.environ.get("GROQ_API_KEY", "")
        if not api_key:
            return self._mock_llm(message)

        system = SYSTEM_PROMPT.replace(
            "{contexte_parc}", contexte_pour_llm(self.parc)
        )

        # historique
        self.historique.append({"role": "user", "content": message})
        messages_envoyes = self.historique[-10:]

        # ajout du system prompt au début
        messages = [{"role": "system", "content": system}] + messages_envoyes

        payload = json.dumps({
            "model": self.modele,   # ex: "llama-3.3-70b-versatile"
            "messages": messages,
            "max_tokens": 1500,
            "temperature": 0.2
        }).encode("utf-8")

        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"⚠️ Erreur API ({e}) → bascule en mode mock")
            return self._mock_llm(message)

        raw = data["choices"][0]["message"]["content"]

        self.historique.append({"role": "assistant", "content": raw})

        return raw

    def _mock_llm(self, message: str) -> str:
        """
        Mode mock — détection d'intention par mots-clés avec priorité stricte.
        Ordre de priorité :
          1. resoudre_panne   (réparé / remplacé / de retour)
          2. planifier_maintenance (maintenance / entretien — sans "planning")
          3. lancer_planning  (planning / relance / calcul / ordonnancement)
          4. declarer_panne   (panne + machine identifiable)
          5. modifier_of      (modifie / change un OF)
          6. creer_of         (crée / nouvel OF)
          7. demande_explication (pourquoi / explique)
          8. consulter_etat   (état / bilan / montre)
          9. inconnu
        """
        from datetime import timedelta
        msg = message.lower()
        now = datetime.now()

        def machine_dans_msg():
            for mid in self.parc.machines:
                if mid.lower() in msg:
                    return mid
            return None

        def duree_en_min():
            m = re.search(r'(\d+)\s*h(?:eure)?', msg)
            if m: return int(m.group(1)) * 60
            m = re.search(r'(\d+)\s*min', msg)
            if m: return int(m.group(1))
            return 120

        def date_dans_msg(fallback_heures=2):
            m = re.search(r'(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2})', msg)
            if m: return m.group(1)
            return (now + timedelta(hours=fallback_heures)).strftime("%d/%m/%Y %H:%M")

        def quantite_dans_msg():
            # cherche "400 000" ou "400000"
            m = re.search(r'(\d[\d\s]{1,8}\d)\b', message)
            if m:
                try: return int(m.group(1).replace(" ", "").replace("\xa0", ""))
                except: pass
            m = re.search(r'\b(\d+)\b', msg)
            if m: return int(m.group(1))
            return 1000

        def produit_gamme():
            for of in self.parc.ordres_fabrication.values():
                if of.nom_produit.lower() in msg:
                    return of.nom_produit, of.gamme_id
            for g in self.parc.gammes.values():
                if g.nom_produit.lower() in msg:
                    return g.nom_produit, g.id
            g = list(self.parc.gammes.values())[0]
            return g.nom_produit, g.id

        # ── 1. RÉSOLUTION PANNE ───────────────────────────────────────
        mots_resol = ["réparé", "reparé", "réparée", "reparee", "remplacé", "remplacee",
                      "de nouveau disponible", "disponible à nouveau", "fixé", "fixee",
                      "est réparée", "est reparee", "technicien a"]
        if any(k in msg for k in mots_resol):
            mid = machine_dans_msg() or list(self.parc.machines.keys())[0]
            return json.dumps({
                "intention": "resoudre_panne", "confiance": 0.96,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {"machine_id": mid, "notes_resolution": message[:120]},
                "message_utilisateur": f"✅ {mid} de nouveau opérationnelle. Recalcul du planning recommandé.",
                "necessite_confirmation": False, "message_confirmation": ""
            })

        # ── 2. MAINTENANCE PRÉVENTIVE ────────────────────────────────
        mots_maint = ["maintenance", "entretien", "révision", "nettoyage cylindre",
                      "maintenance préventive", "planifie une mainten"]
        is_maint = any(k in msg for k in mots_maint)
        is_planning = any(k in msg for k in ["planning", "ordonnancement", "relance", "calcul du"])
        if is_maint and not is_planning:
            mid = machine_dans_msg() or list(self.parc.machines.keys())[0]
            duree = duree_en_min()
            debut = date_dans_msg(fallback_heures=3)
            return json.dumps({
                "intention": "planifier_maintenance", "confiance": 0.94,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {
                    "machine_id": mid, "debut": debut, "duree_min": duree,
                    "description": message[:150], "recurrente": False,
                    "periodicite_jours": 7, "nb_occurrences": 1
                },
                "message_utilisateur": f"🔧 Maintenance planifiée sur {mid} : {duree}min à {debut}.",
                "necessite_confirmation": False, "message_confirmation": ""
            })

        # ── 3. LANCER PLANNING ───────────────────────────────────────
        mots_plan = ["planning", "ordonnancement", "planif", "relance", "lance le calcul",
                     "recalcul", "calcul du planning", "lance le planning", "lancer"]
        if any(k in msg for k in mots_plan):
            cpsat = any(k in msg for k in ["cpsat", "cp-sat", "cp sat", "optimis"])
            solver = "cpsat" if cpsat else "heuristique"
            return json.dumps({
                "intention": "lancer_planning", "confiance": 0.98,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {"horizon_heures": 0, "solver": solver, "of_ids": None},
                "message_utilisateur": f"Lancement ordonnancement (solver={solver}, horizon auto).",
                "necessite_confirmation": False, "message_confirmation": ""
            })

        # ── 4. DÉCLARER PANNE ────────────────────────────────────────
        mots_panne = ["panne", "cassé", "brisé", "tombée en panne", "hors service",
                      "machine arrêtée", "est tombé", "vient de tomber"]
        if any(k in msg for k in mots_panne):
            mid = machine_dans_msg()
            if not mid:
                return json.dumps({
                    "intention": "inconnu", "confiance": 0.45,
                    "validation": {"valide": False,
                                   "erreurs": ["Machine non identifiée — précisez l'ID (ex: HELIO-A, OFFSET-105)"],
                                   "avertissements": [], "suggestions": []},
                    "params": {},
                    "message_utilisateur": "Quelle machine est en panne ? Exemples : HELIO-A, OFFSET-105, GAUF-01",
                    "necessite_confirmation": False, "message_confirmation": ""
                })
            duree = duree_en_min()
            sev = "MAJEURE" if duree >= 240 else ("MODEREE" if duree >= 60 else "MINEURE")
            return json.dumps({
                "intention": "declarer_panne", "confiance": 0.97,
                "validation": {
                    "valide": True, "erreurs": [],
                    "avertissements": [f"⚠️ Impact potentiel sur les OF utilisant {mid}"],
                    "suggestions": ["Recalculer le planning après déclaration"]
                },
                "params": {"machine_id": mid, "duree_estimee_min": duree,
                           "severite": sev, "description": message[:120]},
                "message_utilisateur": f"🔴 Panne {mid} enregistrée ({duree}min, {sev}). Recalcul recommandé.",
                "necessite_confirmation": False, "message_confirmation": ""
            })

        # ── 5. MODIFIER OF ───────────────────────────────────────────
        if any(k in msg for k in ["modifie", "modifier", "change", "repousse", "avance"]):
            of_id = None
            for oid in self.parc.ordres_fabrication:
                if oid.lower() in msg:
                    of_id = oid; break
            if of_id:
                params = {"of_id": of_id}
                if "critique" in msg: params["urgence"] = "CRITIQUE"
                elif "urgent" in msg: params["urgence"] = "URGENT"
                return json.dumps({
                    "intention": "modifier_of", "confiance": 0.88,
                    "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                    "params": params,
                    "message_utilisateur": f"OF {of_id} modifié.",
                    "necessite_confirmation": False, "message_confirmation": ""
                })

        # ── 6. CRÉER OF ──────────────────────────────────────────────
        mots_creer = ["crée", "cree", "créer", "créé", "nouveau", "nouvel", "creer"]
        if any(k in msg for k in mots_creer):
            produit, gamme_id = produit_gamme()
            qte = quantite_dans_msg()
            lot = max(1, qte // 2)
            urgence = "CRITIQUE" if "critique" in msg else ("URGENT" if "urgent" in msg else "NORMAL")
            deadline = date_dans_msg(fallback_heures=48)
            of_id = f"OF-{now.strftime('%Y%m%d%H%M%S')}"
            return json.dumps({
                "intention": "creer_of", "confiance": 0.92,
                "validation": {
                    "valide": True, "erreurs": [],
                    "avertissements": (["⚠️ OF urgent — vérifier disponibilité machines"] if urgence in ("URGENT","CRITIQUE") else []),
                    "suggestions": (["Activer parallelisme_force pour tenir le délai"] if urgence in ("URGENT","CRITIQUE") else [])
                },
                "params": {
                    "id": of_id, "nom_produit": produit, "gamme_id": gamme_id,
                    "quantite_cible": qte, "taille_lot": lot, "unite": "unité",
                    "urgence": urgence, "client": "", "reference_commande": "",
                    "date_lancement_souhaitee": now.strftime("%d/%m/%Y %H:%M"),
                    "date_fin_souhaitee": deadline,
                    "parallelisme_force": urgence in ("URGENT","CRITIQUE"),
                    "machines_forcees": {}, "machines_interdites": [],
                    "notes": message[:200],
                },
                "message_utilisateur": f"OF {of_id} créé : {qte:,} {produit} ({urgence}), deadline {deadline}.",
                "necessite_confirmation": False, "message_confirmation": ""
            })

        # ── 7. DEMANDE D'EXPLICATION ─────────────────────────────────
        if any(k in msg for k in ["pourquoi", "explique", "comment", "raison", "priorité", "prioritaire"]):
            ofs = self.parc.of_a_planifier()[:5]
            expl = "Ordre de priorité calculé par le moteur :\n"
            for i, of in enumerate(ofs, 1):
                retard_str = " ⚠️ EN RETARD (+500pts)" if of.en_retard else ""
                expl += f"  #{i} {of.id} — {of.urgence.name}, score={of.poids_priorite}{retard_str}\n"
            expl += "\nLe score = urgence×100 + retard×500 + taille_lot/100."
            return json.dumps({
                "intention": "demande_explication", "confiance": 0.90,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {},
                "message_utilisateur": expl,
                "necessite_confirmation": False, "message_confirmation": ""
            })

        # ── 8. CONSULTER ÉTAT ────────────────────────────────────────
        if any(k in msg for k in ["état", "etat", "status", "montre", "affiche", "bilan", "résumé"]):
            return json.dumps({
                "intention": "consulter_etat", "confiance": 0.95,
                "validation": {"valide": True, "erreurs": [], "avertissements": [], "suggestions": []},
                "params": {"filtre": "all"},
                "message_utilisateur": "Voici l'état actuel du parc de production.",
                "necessite_confirmation": False, "message_confirmation": ""
            })

        # ── 9. INCONNU ───────────────────────────────────────────────
        return json.dumps({
            "intention": "inconnu", "confiance": 0.30,
            "validation": {"valide": False,
                           "erreurs": ["Demande non reconnue"],
                           "avertissements": [], "suggestions": []},
            "params": {},
            "message_utilisateur": (
                "Je n'ai pas compris. Essayez :\n"
                "  • 'état du parc'\n"
                "  • 'panne HELIO-A 3h'\n"
                "  • 'lance le planning'\n"
                "  • 'crée OF 500 000 ETI_BOISSON_HELIO urgent'"
            ),
            "necessite_confirmation": False, "message_confirmation": ""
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
        import math, traceback
        from solver import MoteurOrdonnancement, MoteurOrdonnanCPSAT, afficher_gantt

        # Calcul automatique de l'horizon depuis la charge réelle
        horizon_demande = int(params.get("horizon_heures", 0))
        horizon = self._calculer_horizon_auto() if horizon_demande == 0 else horizon_demande
        solver_type = params.get("solver", "heuristique").lower()
        of_ids = params.get("of_ids")

        print(f"\n  ⚙️  Lancement ordonnancement — horizon={horizon}h, solver={solver_type}")

        MoteurClass = MoteurOrdonnanCPSAT if "cpsat" in solver_type or "cp" in solver_type else MoteurOrdonnancement
        kwargs = {} if MoteurClass == MoteurOrdonnanCPSAT else {"nb_iterations_ls": 300}

        try:
            moteur = MoteurClass(parc=self.parc, horizon_heures=horizon, timeout_sec=45, **kwargs)
            resultat = moteur.planifier(of_ids=of_ids)
        except Exception as e:
            tb = traceback.format_exc()
            print(f"  ❌ Erreur solver : {e}")
            print(tb)
            return {
                "succes": False,
                "message": f"Erreur lors du calcul : {e}. Essayer d'augmenter l'horizon ou réduire les OF.",
                "detail_technique": str(e),
            }

        self.dernier_resultat = resultat
        afficher_gantt(resultat, largeur=64, par="machine")

        # Diagnostic rapide
        non_plan = [t for t in resultat.taches if t.debut_planifie is None]
        avertissements = []
        if non_plan:
            oids = list(set(t.of_id for t in non_plan))
            avertissements.append(
                f"⚠️  {len(non_plan)} tâches non planifiées sur : {', '.join(oids)}. "
                f"Horizon actuel : {horizon}h. Essayer horizon={horizon*2}h."
            )
        goulots = [mid for mid, tx in resultat.taux_utilisation_machines.items() if tx >= 80]
        if goulots:
            avertissements.append(f"🔴 Goulots détectés : {', '.join(goulots)}")

        return {
            "succes": True,
            "makespan_h": round(resultat.makespan_minutes / 60, 1),
            "of_en_retard": resultat.nb_of_en_retard,
            "retard_total_h": round(resultat.retard_total_minutes / 60, 1),
            "temps_calcul_ms": round(resultat.temps_calcul_sec * 1000, 1),
            "taux_utilisation": resultat.taux_utilisation_machines,
            "avertissements": avertissements,
            "message": (
                f"✅ Planning calculé ({solver_type}) : makespan {round(resultat.makespan_minutes/60,1)}h, "
                f"{resultat.nb_of_en_retard} OF en retard, calcul {round(resultat.temps_calcul_sec*1000)}ms."
            ),
            "recommande_planning": False,
        }

    def _calculer_horizon_auto(self, marge: float = 1.8) -> int:
        """Calcule l'horizon minimum depuis la charge réelle des OF en attente."""
        import math
        charge: dict[str, float] = {}
        for of in self.parc.of_a_planifier():
            gamme = self.parc.get_gamme(of.gamme_id)
            if not gamme:
                continue
            for op in gamme.operations:
                if not op.machines_compatibles:
                    continue
                m = self.parc.get_machine(op.machines_compatibles[0])
                if not m:
                    continue
                vit = m.vitesse_par_produit.get(of.nom_produit, m.vitesse_production) or 1
                charge[m.type_machine] = charge.get(m.type_machine, 0) + of.quantite_cible / vit
        nb = {m.type_machine: 0 for m in self.parc.machines.values()}
        for m in self.parc.machines.values():
            nb[m.type_machine] += 1
        if not charge:
            return 168
        max_eff = max(ch / nb.get(mt, 1) for mt, ch in charge.items())
        return max(72, math.ceil(max_eff * marge) + 48)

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