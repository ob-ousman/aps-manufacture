# APS MIRA — Manufacturing Intelligence & Resource Agent

> **Prototype d'Advanced Planning & Scheduling (APS) augmenté par un agent IA conversationnel.**  
> APS MIRA explore la manière dont un opérateur industriel peut interagir en langage naturel avec un système d'ordonnancement, consulter l'état du parc, déclarer des aléas et déclencher des actions métier contrôlées.

[![Python](https://img.shields.io/badge/Python-3.x-blue?logo=python)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi)](https://fastapi.tiangolo.com/)
[![LLM](https://img.shields.io/badge/AI-LLM%20Agents-7C3AED)](#agent-ia-mira)
[![Optimization](https://img.shields.io/badge/Optimization-OR--Tools-orange)](https://developers.google.com/optimization)

---

## 1. Présentation

APS MIRA (*Manufacturing Intelligence & Resource Agent*) est un prototype logiciel d'aide à la planification et à l'ordonnancement de production dans un environnement industriel de fabrication, notamment adapté aux contraintes d'une activité d'impression et d'emballage.

Le projet associe deux briques :

1. **Un moteur APS**, chargé de construire un planning de production en tenant compte des ordres de fabrication, des gammes opératoires, des machines, des capacités et des aléas.
2. **Un agent IA conversationnel**, qui interprète les demandes formulées en langage naturel, les transforme en intentions et paramètres structurés, puis peut déclencher les fonctions métier correspondantes après validation.

L'objectif est de rendre les opérations de planification plus accessibles aux équipes métier, sans déléguer aveuglément les décisions opérationnelles au modèle de langage.

> **Statut du projet :** prototype / démonstrateur technique. Le dépôt présente une architecture applicative et des scénarios de démonstration locaux. Il ne constitue pas, à lui seul, une preuve de déploiement industriel en production.

## 2. Problématique métier

Dans un environnement de production, la planification doit composer avec plusieurs contraintes :

- ordres de fabrication et dates de livraison ;
- produits, quantités, lots et gammes opératoires ;
- compatibilité et disponibilité des machines ;
- temps de production et temps de réglage (*setups*) ;
- équipes et plages de travail ;
- urgences, retards et priorités ;
- pannes, maintenances et autres aléas.

Une modification opérationnelle peut avoir des conséquences sur plusieurs ordres de fabrication. APS MIRA vise à rapprocher l'interface utilisateur de ces mécanismes de planification et à faciliter la compréhension des décisions du moteur.

## 3. Fonctionnalités

### 3.1 Agent IA conversationnel

L'agent MIRA reçoit une demande en langage naturel et cherche à identifier l'intention métier correspondante.

Exemples de familles d'intentions présentes dans le code :

| Intention | Exemple d'usage |
|---|---|
| `creer_of` | Créer un ordre de fabrication |
| `modifier_of` | Modifier une quantité, une urgence ou une échéance |
| `declarer_panne` | Signaler une panne machine |
| `resoudre_panne` | Signaler le retour en service d'une machine |
| `planifier_maintenance` | Planifier une opération de maintenance |
| `lancer_planning` | Déclencher ou recalculer l'ordonnancement |
| `consulter_etat` | Consulter l'état du parc |
| `consulter_planning` | Consulter le planning |
| `demande_explication` | Demander une explication sur une décision |

Le prompt système fournit au modèle le contexte du parc industriel ainsi que les intentions et les règles métier attendues.

### 3.2 Réponses structurées et validation

L'agent attend une réponse structurée contenant notamment :

- l'intention détectée ;
- un score de confiance ;
- les paramètres extraits ;
- le résultat des validations ;
- les erreurs et avertissements ;
- les suggestions ;
- l'éventuel besoin de confirmation.

La réponse du modèle est parsée puis convertie en objets Python. Une validation complémentaire côté application vérifie certaines contraintes métier avant toute exécution.

Le mécanisme d'exécutabilité contrôle notamment la validité de la réponse, l'intention reconnue et un seuil de confiance. Les actions qui nécessitent une confirmation sont bloquées tant que cette confirmation n'est pas fournie.

### 3.3 Intégration multi-fournisseurs LLM

Le module `llm/client.py` fournit une interface commune pour plusieurs fournisseurs :

- **Groq** — API compatible avec le format OpenAI ;
- **Anthropic** — API Claude ;
- **Ollama** — exécution via un serveur local.

Le fournisseur peut être sélectionné par configuration ou détecté à partir des variables d'environnement disponibles. Un mode mock permet de tester une partie des interactions sans fournisseur LLM configuré.

L'implémentation actuelle utilise un client Python basé sur `urllib.request` ; elle ne repose pas sur LangChain ou LangGraph dans l'état visible de ce dépôt.

### 3.4 Ordonnancement et optimisation

Le projet propose plusieurs approches de planification :

- **Approche heuristique** : dispatching par priorité et amélioration par recherche locale (*Local Search*).
- **Approche CP-SAT** : formulation d'un problème de contraintes avec OR-Tools, lorsque la dépendance est installée.
- **Gestion des aléas** : simulation d'une panne, identification des ordres de fabrication impactés et recalcul du planning.

Les résultats de planification exposent notamment le nombre de tâches planifiées ou bloquées, les ordres en retard, le *makespan* et la stratégie utilisée.

### 3.5 API applicative

Le backend repose sur FastAPI et expose des routes documentées dans `api/main.py` pour :

- l'état du parc et les machines ;
- les gammes opératoires ;
- les ordres de fabrication ;
- le lancement et la consultation du planning ;
- les aléas et la maintenance ;
- les échanges avec l'agent IA ;
- les événements temps réel via WebSocket.

La documentation interactive FastAPI est accessible sur `/docs` lorsque le backend est démarré.

## 4. Architecture

```mermaid
flowchart TD
    U["Opérateur / utilisateur"] --> UI["Interface web ou client API"]
    UI --> API["FastAPI"]
    API --> AGENT["Agent MIRA"]
    AGENT --> CTX["Contexte dynamique du parc"]
    CTX --> DATA["Machines · Gammes · OF · Aléas"]
    AGENT --> CLIENT["Client LLM unifié"]
    CLIENT --> PROVIDERS["Groq · Anthropic · Ollama"]
    PROVIDERS --> AGENT
    AGENT --> PARSE["Parsing JSON et validation Python"]
    PARSE --> GATE{"Réponse exécutable ?"}
    GATE -->|"Non"| FEEDBACK["Retour : erreur / clarification"]
    GATE -->|"Oui, confirmation si requise"| ACTIONS["Handlers métier"]
    ACTIONS --> SOLVER["Moteur d'ordonnancement"]
    SOLVER --> HEUR["Heuristique + Local Search"]
    SOLVER --> CPSAT["OR-Tools CP-SAT"]
    HEUR --> RESULT["Résultat du planning"]
    CPSAT --> RESULT
    RESULT --> API
    API --> UI
```

### Flux de traitement d'une demande

1. L'utilisateur formule une demande en langage naturel.
2. L'agent construit un prompt à partir de la demande et du contexte courant du parc.
3. Le client appelle le fournisseur LLM configuré.
4. La réponse est analysée et convertie en structure métier.
5. Les validations Python vérifient les contraintes prises en charge par l'application.
6. Si la réponse est exécutable et si les confirmations requises sont satisfaites, le handler correspondant est appelé.
7. L'action métier peut modifier le parc ou déclencher le moteur de planification.
8. Le résultat est retourné à l'utilisateur.

## 5. Organisation du dépôt

```text
aps-manufacture/
├── api/          # Backend FastAPI, routes et WebSocket
├── data/         # Données et configuration du parc de démonstration
├── frontend/     # Interface utilisateur
├── llm/          # Agent, client LLM, contexte et schémas de réponse
├── models/       # Objets métier : parc, machines, OF, gammes et aléas
├── solver/       # Moteurs d'ordonnancement et structures de résultats
├── demo_local.py # Démonstrations locales
├── requirements.txt
└── Readme.md
```

### Modules IA

| Fichier | Responsabilité |
|---|---|
| `llm/agent.py` | Prompt système, traitement des demandes, parsing, validation et handlers d'actions |
| `llm/client.py` | Détection du fournisseur et appels aux APIs LLM |
| `llm/contexte.py` | Sérialisation de l'état du parc en contexte JSON |
| `llm/schemas.py` | Types d'intentions, structures de réponse et validation d'exécutabilité |

### Modules applicatifs

| Répertoire | Responsabilité |
|---|---|
| `api/` | Exposition des fonctions via HTTP et WebSocket |
| `models/` | Modélisation des objets et règles métier |
| `solver/` | Calcul des plannings et optimisation |
| `data/` | Parc et données utilisés pour les scénarios de démonstration |
| `frontend/` | Interface de consultation et d'interaction |

## 6. Installation

### Prérequis

- Python 3.10 ou supérieur recommandé ;
- `pip` ;
- une clé API pour Groq ou Anthropic, ou un serveur Ollama local si l'on souhaite utiliser un LLM réel ;
- OR-Tools en option pour activer le solveur CP-SAT réel.

### Récupérer le projet

```bash
git clone https://github.com/ob-ousman/aps-manufacture.git
cd aps-manufacture
```

### Créer un environnement virtuel

```bash
python -m venv .venv
source .venv/bin/activate
```

Sous Windows :

```powershell
.venv\Scripts\activate
```

### Installer les dépendances

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

Pour activer le solveur CP-SAT réel :

```bash
pip install ortools
```

## 7. Configuration LLM

Ne placez jamais de clé API dans le code source, dans le README ou dans un commit Git.

Exemple de configuration pour une session locale :

```bash
export LLM_PROVIDER="groq"
export GROQ_API_KEY="your_groq_api_key"
```

Pour Anthropic :

```bash
export LLM_PROVIDER="anthropic"
export ANTHROPIC_API_KEY="your_anthropic_api_key"
```

Pour Ollama :

```bash
export LLM_PROVIDER="ollama"
export OLLAMA_BASE_URL="http://localhost:11434"
```

Les noms de fournisseurs et les modèles par défaut sont définis dans `llm/client.py`. Vérifiez les modèles disponibles auprès de chaque fournisseur avant utilisation.

Sans fournisseur configuré, l'application peut basculer vers un mode mock de détection par mots-clés. Ce mode est utile pour certains tests locaux, mais ne doit pas être confondu avec une compréhension réelle par LLM.

## 8. Exécution

### Démonstrations locales

Le script `demo_local.py` propose un menu de scénarios :

```bash
python demo_local.py
```

Il est également possible de lancer un scénario directement :

```bash
python demo_local.py 1     # Solveur heuristique
python demo_local.py 2     # Solveur CP-SAT
python demo_local.py 3     # Simulation d'aléa / panne
python demo_local.py 4     # Agent MIRA en conversation terminal
python demo_local.py all   # Enchaînement des scénarios
```

### Démarrer l'API

```bash
uvicorn api.main:app --reload --port 8000
```

Puis ouvrir :

- Swagger UI : http://localhost:8000/docs
- ReDoc : http://localhost:8000/redoc

### Interface web

Le frontend est situé dans `frontend/`. Le README initial du dépôt indique un lancement depuis `frontend/index.html`. Selon le navigateur et les ressources utilisées, un serveur HTTP local peut être nécessaire pour servir correctement les fichiers statiques.

## 9. Exemples de demandes à tester

Les exemples ci-dessous illustrent les types d'interactions visés par l'agent. Les paramètres et les résultats dépendent du parc chargé et des données disponibles.

```text
Affiche l'état du parc de production.
```

```text
Déclare une panne de la machine HELIO-A pour une durée de trois heures.
```

```text
Lance le planning avec le solveur CP-SAT.
```

```text
Crée un ordre de fabrication urgent de 500 000 unités pour le produit ETI_BOISSON_HELIO.
```

```text
Explique pourquoi cet ordre de fabrication est en retard.
```

## 10. Choix techniques et points d'attention

### Choix d'architecture

- **Séparation des responsabilités** : l'agent interprète la demande ; les fonctions Python portent les opérations métier ; le solver calcule le planning.
- **Contexte explicite** : l'état du parc est sérialisé en JSON puis injecté dans le prompt.
- **Sorties structurées** : le modèle doit retourner une intention et des paramètres exploitables par l'application.
- **Validation côté Python** : les paramètres issus du LLM ne sont pas considérés comme fiables par défaut.
- **Abstraction multi-fournisseurs** : le client unifié limite le couplage à un fournisseur de modèle.
- **Approches de planification comparables** : le prototype permet d'expérimenter avec une heuristique et CP-SAT.

### Limites connues et travaux à prévoir avant toute production

Ce dépôt est un prototype. Une mise en production nécessiterait notamment :

- gestion centralisée et rotation des secrets ;
- authentification, autorisation et contrôle d'accès aux endpoints ;
- validation stricte des entrées et des sorties de chaque action ;
- journalisation structurée, audit des décisions et traçabilité des actions ;
- tests unitaires, tests d'intégration et tests de non-régression ;
- gestion robuste des timeouts, retries, quotas et indisponibilités des fournisseurs ;
- évaluation systématique de la qualité des réponses LLM et des taux d'erreur ;
- mesure de la latence, des coûts et de la consommation de tokens ;
- persistance durable de l'état du parc et de l'historique ;
- revue de sécurité des échanges réseau, du CORS et de la configuration TLS ;
- déploiement conteneurisé, supervision et stratégie de reprise.

**Sécurité TLS :** le code du client LLM contient un mécanisme de fallback qui peut désactiver la vérification des certificats en cas d'échec de configuration SSL. Ce comportement doit être corrigé avant un usage réel : il faut conserver la vérification TLS et configurer correctement le magasin de certificats.

## 11. Pistes d'évolution

- Ajouter une suite de tests automatisés pour chaque intention et handler.
- Renforcer les schémas d'entrée/sortie et les validations indépendantes du LLM.
- Ajouter une couche de persistance et un audit des actions.
- Mettre en place des évaluations LLM sur un jeu de requêtes métier représentatives.
- Instrumenter latence, coût, taux d'échec et qualité des réponses.
- Renforcer l'authentification, les rôles et les autorisations par action.
- Étudier une orchestration par graphe d'états ou framework d'agents si la complexité des workflows le justifie.

## 12. Technologies

| Domaine | Technologies |
|---|---|
| Langage | Python |
| API | FastAPI, Uvicorn, REST, WebSocket |
| Validation | Pydantic et schémas Python |
| LLM | Groq, Anthropic, Ollama |
| Agent | Prompt engineering, intention detection, JSON structuré, handlers Python |
| Optimisation | Heuristiques, Priority Dispatching, Local Search, OR-Tools CP-SAT |
| Interface | Frontend web |
| Données métier | Machines, gammes, ordres de fabrication, aléas |

---

## Auteur

**Ousmanou Boukar**  
GitHub : [@ob-ousman](https://github.com/ob-ousman)

Dépôt : [github.com/ob-ousman/aps-manufacture](https://github.com/ob-ousman/aps-manufacture)

---

*APS MIRA est un projet de prototypage et d'exploration technique autour de l'IA générative appliquée à l'ordonnancement industriel. Les fonctionnalités décrites correspondent aux éléments visibles dans le code du dépôt ; les pistes d'évolution ne sont pas présentées comme déjà implémentées.*
