"""
api/main.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
API REST + WebSocket — APS Imprimerie & Emballage

Démarrage :
    uvicorn api.main:app --reload --port 8000

Documentation interactive :
    http://localhost:8000/docs      (Swagger UI)
    http://localhost:8000/redoc     (ReDoc)

Endpoints :
    GET    /health
    ── Parc ──────────────────────────────────────────────────
    GET    /parc                        état global
    GET    /parc/machines               liste machines
    GET    /parc/machines/{id}          détail machine
    PUT    /parc/machines/{id}          modifier machine
    GET    /parc/gammes                 liste gammes
    ── OF ────────────────────────────────────────────────────
    GET    /of                          liste OF
    POST   /of                          créer OF
    GET    /of/{id}                     détail OF
    PUT    /of/{id}                     modifier OF
    DELETE /of/{id}                     supprimer OF
    ── Planning ──────────────────────────────────────────────
    POST   /planning/lancer             lancer solver
    GET    /planning/resultat           dernier résultat
    GET    /planning/gantt              données Gantt JSON
    GET    /planning/non-planifiees     tâches non planifiées
    ── Aléas ─────────────────────────────────────────────────
    GET    /aleas                       aléas actifs
    POST   /aleas/panne                 déclarer panne
    POST   /aleas/maintenance           planifier maintenance
    DELETE /aleas/{id}                  résoudre / annuler
    ── LLM (ARIA) ────────────────────────────────────────────
    POST   /aria/message                envoyer un message
    GET    /aria/historique             historique conversation
    DELETE /aria/historique             réinitialiser
    ── WebSocket ─────────────────────────────────────────────
    WS     /ws                          events temps réel
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.app_state   import AppState
from api.routers import parc_router, of_router, planning_router, aleas_router, aria_router
from api.ws      import ws_manager

# ══════════════════════════════════════════════════════════════
# APP
# ══════════════════════════════════════════════════════════════

app = FastAPI(
    title="APS — Planificateur industriel",
    description="API de planification de production pour parc imprimerie & emballage.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # restreindre en prod
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── État global partagé ───────────────────────────────────────
state = AppState()
app.state.aps = state

# ── Routers ───────────────────────────────────────────────────
app.include_router(parc_router,     prefix="/parc",     tags=["Parc"])
app.include_router(of_router,       prefix="/of",       tags=["Ordres de fabrication"])
app.include_router(planning_router, prefix="/planning", tags=["Planning"])
app.include_router(aleas_router,    prefix="/aleas",    tags=["Aléas"])
app.include_router(aria_router,     prefix="/aria",     tags=["ARIA — Agent LLM"])


# ── Health ────────────────────────────────────────────────────
@app.get("/health", tags=["Système"])
def health():
    aps: AppState = app.state.aps
    return {
        "status": "ok",
        "parc":   aps.parc.nom,
        "machines": len(aps.parc.machines),
        "of_actifs": len(aps.parc.of_a_planifier()),
        "planning_disponible": aps.dernier_resultat is not None,
    }


# ── WebSocket ─────────────────────────────────────────────────
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """
    Canal temps réel — push d'événements vers le frontend.
    Events émis :
      { "event": "planning_done",   "data": { makespan_h, of_en_retard, ... } }
      { "event": "panne_declaree",  "data": { machine_id, fin_estimee, ... } }
      { "event": "panne_resolue",   "data": { machine_id } }
      { "event": "of_cree",         "data": { of_id, ... } }
      { "event": "of_modifie",      "data": { of_id, ... } }
    """
    await ws_manager.connect(ws)
    try:
        while True:
            # Ping côté client pour maintenir la connexion
            data = await ws.receive_text()
            if data == "ping":
                await ws.send_text('{"event":"pong"}')
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)