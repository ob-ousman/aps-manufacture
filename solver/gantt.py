"""
solver/gantt.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Deux modes de visualisation du planning :
  1. afficher_gantt()         → Gantt textuel propre dans le terminal
  2. generer_gantt_html()     → Gantt HTML interactif (zoom, hover, deadlines)
  3. afficher_planning_detaille() → Tableau texte tâche par tâche
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations
import json
import os
from datetime import datetime, timedelta
from .structures import ResultatPlanning, StatutTache


# ══════════════════════════════════════════════════════════════
# PALETTE COULEURS (terminal + HTML)
# ══════════════════════════════════════════════════════════════

SYMBOLES_TERMINAL = ["█", "▓", "▒", "■", "◆", "●", "◉", "▪", "◼", "▸"]

COULEURS_HTML = [
    "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
    "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
    "#d37295", "#fabfd2", "#8cd17d", "#b6992d", "#499894",
]


def _palette_of(of_ids: list[str]) -> dict[str, tuple[str, str]]:
    """Retourne {of_id: (symbole_terminal, couleur_html)}."""
    of_ids_sorted = sorted(set(of_ids))
    result = {}
    for i, oid in enumerate(of_ids_sorted):
        sym = SYMBOLES_TERMINAL[i % len(SYMBOLES_TERMINAL)]
        col = COULEURS_HTML[i % len(COULEURS_HTML)]
        result[oid] = (sym, col)
    return result


# ══════════════════════════════════════════════════════════════
# 1. GANTT TERMINAL
# ══════════════════════════════════════════════════════════════

def afficher_gantt(
    resultat: ResultatPlanning,
    largeur: int = 80,
    par: str = "machine",
):
    """
    Gantt textuel propre dans le terminal.

    Améliorations vs v1 :
      - Setup affiché comme bloc distinct (symbole léger)
      - Labels uniquement si la barre est assez large (pas d'écrasement)
      - Tâches non planifiées listées sous le Gantt
      - Axe temporel correct avec marqueurs J+N
      - Deadlines marquées si elles tombent dans la fenêtre
    """
    planifiees = [t for t in resultat.taches if t.debut_planifie and t.fin_planifiee]
    non_plan   = [t for t in resultat.taches if not t.debut_planifie]

    if not planifiees:
        print("  Aucune tâche planifiée à afficher.")
        if non_plan:
            print(f"  ⚠️  {len(non_plan)} tâches non planifiées !")
        return

    t_min = min(t.debut_planifie for t in planifiees)
    t_max = max(t.fin_planifiee  for t in planifiees)
    duree_totale_min = max(1, (t_max - t_min).total_seconds() / 60)

    of_ids  = sorted(set(t.of_id for t in planifiees))
    palette = _palette_of(of_ids)

    # ── En-tête ──────────────────────────────────────────────
    print(f"\n{'═'*(largeur+14)}")
    print(f"  GANTT — {t_min.strftime('%d/%m/%Y %H:%M')} → {t_max.strftime('%d/%m/%Y %H:%M')}"
          f"  ({int(duree_totale_min//60)}h{int(duree_totale_min%60):02d}min)")
    print(f"{'═'*(largeur+14)}")

    # Légende compacte
    leg = "  Légende : "
    for oid in of_ids:
        sym, _ = palette[oid]
        short  = oid.replace("OF-", "")
        leg   += f"{sym}{short}  "
    print(leg)
    print(f"  (s = setup)  (· = créneau hors quart)")
    print(f"{'─'*(largeur+14)}")

    # ── Corps du Gantt ────────────────────────────────────────
    if par == "machine":
        groupes = resultat.taches_par_machine()
        # Inclure toutes les machines du résultat (même vides)
        all_machines = sorted(groupes.keys())
    else:
        groupes  = resultat.taches_par_of()
        all_machines = sorted(groupes.keys())

    for gid in all_machines:
        taches_g = [t for t in groupes.get(gid, []) if t.debut_planifie]
        if not taches_g:
            continue

        barre = [" "] * largeur

        for t in taches_g:
            sym, _ = palette.get(t.of_id, ("?", "#000"))
            sym_setup = "s"

            # Position setup
            if t.setup_min > 0 and t.debut_planifie:
                debut_setup = t.debut_planifie
                fin_setup   = t.debut_planifie + timedelta(minutes=t.setup_min)
                p0 = _pos(debut_setup, t_min, duree_totale_min, largeur)
                p1 = _pos(fin_setup,   t_min, duree_totale_min, largeur)
                for i in range(p0, min(p1, largeur)):
                    barre[i] = sym_setup

            # Position production (après setup)
            debut_prod = t.debut_planifie + timedelta(minutes=t.setup_min)
            fin_prod   = t.fin_planifiee
            p0 = _pos(debut_prod, t_min, duree_totale_min, largeur)
            p1 = _pos(fin_prod,   t_min, duree_totale_min, largeur)
            p1 = max(p1, p0 + 1)

            for i in range(p0, min(p1, largeur)):
                barre[i] = sym

            # Label court centré si assez large (min 6 chars)
            width_bar = p1 - p0
            label = f"{t.of_id.replace('OF-','')[:4]}o{t.numero_operation}"
            if width_bar >= len(label) + 2:
                centre = p0 + width_bar // 2 - len(label) // 2
                for j, c in enumerate(label):
                    idx = centre + j
                    if 0 <= idx < largeur and barre[idx] not in (" ", "s"):
                        barre[idx] = c

        ligne = "".join(barre)
        print(f"  {gid:<12} |{ligne}|")

    # ── Axe temporel ─────────────────────────────────────────
    print(f"  {'':12} |", end="")
    _axe_temps(t_min, t_max, largeur)
    print(f"{'─'*(largeur+14)}")

    # ── Tâches non planifiées ─────────────────────────────────
    if non_plan:
        print(f"\n  ⚠️  TÂCHES NON PLANIFIÉES ({len(non_plan)}) :")
        # Regrouper par OF
        by_of: dict[str, list] = {}
        for t in non_plan:
            by_of.setdefault(t.of_id, []).append(t)
        for oid, taches in sorted(by_of.items()):
            ops = ", ".join(f"OP{t.numero_operation:02d}" for t in taches)
            print(f"     {oid:<12} → {ops}")
        print(f"  💡 Cause probable : horizon trop court ou quarts non compatibles.")

    print(f"{'═'*(largeur+14)}\n")


def _pos(dt: datetime, t_min: datetime, duree_totale_min: float, largeur: int) -> int:
    """Convertit un datetime en position dans la barre."""
    elapsed = (dt - t_min).total_seconds() / 60
    return max(0, min(largeur, int(elapsed / duree_totale_min * largeur)))


def _axe_temps(t_min: datetime, t_max: datetime, largeur: int, nb_marks: int = 6):
    """Affiche un axe temporel lisible avec J+N."""
    duree_min = (t_max - t_min).total_seconds() / 60
    ligne = [" "] * largeur
    labels = []

    for i in range(nb_marks + 1):
        pos = int(i / nb_marks * largeur)
        dt  = t_min + timedelta(minutes=i / nb_marks * duree_min)
        delta_h = (dt - t_min).total_seconds() / 3600

        if delta_h < 48:
            mark = dt.strftime("%H:%M")
        else:
            jours = int(delta_h // 24)
            mark  = f"J+{jours}"

        pos = min(pos, largeur - len(mark))
        labels.append((pos, mark))
        if 0 <= pos < largeur:
            ligne[pos] = "┬"

    print("".join(ligne) + "|")
    print(f"  {'':12}  ", end="")
    cursor = 0
    for pos, mark in labels:
        print(" " * max(0, pos - cursor) + mark, end="")
        cursor = pos + len(mark)
    print()


# ══════════════════════════════════════════════════════════════
# 2. GANTT HTML INTERACTIF
# ══════════════════════════════════════════════════════════════

def generer_gantt_html(
    resultat: ResultatPlanning,
    parc=None,
    fichier_sortie: str = "gantt.html",
    titre: str = "Planning de production",
) -> str:
    """
    Génère un fichier HTML autonome avec un Gantt interactif.

    Fonctionnalités :
      • Zoom horizontal (molette ou boutons)
      • Scroll vertical si beaucoup de machines
      • Hover → tooltip détaillé (OF, opération, durée, setup, deadline)
      • Couleur par OF + hachure pour le setup
      • Ligne deadline en rouge si retard
      • Tâches non planifiées listées en bas en rouge
      • Taux d'utilisation par machine affiché dans la légende
      • Filtre par OF (clic sur la légende)

    Args:
        resultat       : ResultatPlanning sorti du solver
        parc           : ParcIndustriel (optionnel — pour les noms complets)
        fichier_sortie : Chemin du fichier HTML à créer
        titre          : Titre affiché dans la page

    Returns:
        Chemin absolu du fichier créé.
    """
    planifiees = [t for t in resultat.taches if t.debut_planifie and t.fin_planifiee]
    non_plan   = [t for t in resultat.taches if not t.debut_planifie]

    if not planifiees:
        print("  Aucune tâche planifiée — HTML non généré.")
        return ""

    t_min = min(t.debut_planifie for t in planifiees)
    t_max = max(t.fin_planifiee  for t in planifiees)

    of_ids  = sorted(set(t.of_id for t in planifiees))
    palette = {oid: COULEURS_HTML[i % len(COULEURS_HTML)]
               for i, oid in enumerate(of_ids)}

    # ── Sérialiser les données pour JS ───────────────────────
    tasks_data = []
    for t in planifiees:
        has_retard = (t.deadline and t.fin_planifiee > t.deadline)
        setup_end  = t.debut_planifie + timedelta(minutes=t.setup_min) if t.setup_min else None
        tasks_data.append({
            "id":          t.id,
            "of_id":       t.of_id,
            "machine":     t.machine_assignee or "?",
            "op":          t.numero_operation,
            "nom_op":      t.nom_operation,
            "debut":       t.debut_planifie.isoformat(),
            "fin":         t.fin_planifiee.isoformat(),
            "setup_fin":   setup_end.isoformat() if setup_end else None,
            "duree_min":   t.duree_min,
            "setup_min":   t.setup_min,
            "deadline":    t.deadline.isoformat() if t.deadline else None,
            "retard":      has_retard,
            "color":       palette.get(t.of_id, "#888"),
        })

    # Machines triées
    machines = sorted(set(t.machine_assignee for t in planifiees if t.machine_assignee))

    # Taux d'utilisation
    taux = {mid: round(tx, 1)
            for mid, tx in resultat.taux_utilisation_machines.items()}

    # Non planifiées
    non_plan_data = [
        {"id": t.id, "of_id": t.of_id, "op": t.numero_operation, "nom_op": t.nom_operation}
        for t in non_plan
    ]

    # Infos résumé
    summary = {
        "titre":        titre,
        "strategie":    resultat.strategie_utilisee,
        "makespan_h":   round(resultat.makespan_minutes / 60, 1),
        "of_en_retard": resultat.nb_of_en_retard,
        "retard_h":     round(resultat.retard_total_minutes / 60, 1),
        "calcul_ms":    round(resultat.temps_calcul_sec * 1000),
        "t_min":        t_min.isoformat(),
        "t_max":        t_max.isoformat(),
    }

    # ── Template HTML ─────────────────────────────────────────
    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{titre}</title>
  <style>
    :root {{
      --row-h: 36px;
      --label-w: 140px;
      --header-h: 56px;
      --bg: #1a1a2e;
      --surface: #16213e;
      --surface2: #0f3460;
      --text: #e0e0e0;
      --text-dim: #888;
      --border: #333;
      --accent: #e94560;
      --setup-opacity: 0.35;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: 'Segoe UI', system-ui, sans-serif; background: var(--bg); color: var(--text); }}

    /* ── Layout ── */
    #app {{ display: flex; flex-direction: column; height: 100vh; }}
    #topbar {{ background: var(--surface); padding: 10px 16px; border-bottom: 1px solid var(--border); display: flex; align-items: center; gap: 16px; flex-shrink: 0; }}
    #topbar h1 {{ font-size: 15px; font-weight: 600; }}
    .kpi {{ background: var(--surface2); padding: 4px 10px; border-radius: 4px; font-size: 12px; }}
    .kpi span {{ font-weight: 700; color: #7dd3fc; }}
    .kpi.warn span {{ color: var(--accent); }}
    #controls {{ margin-left: auto; display: flex; gap: 8px; }}
    button {{ background: var(--surface2); border: 1px solid var(--border); color: var(--text); padding: 4px 10px; border-radius: 4px; cursor: pointer; font-size: 12px; }}
    button:hover {{ background: #1a4a7a; }}

    /* ── Gantt ── */
    #gantt-wrap {{ display: flex; flex: 1; overflow: hidden; }}
    #label-col {{ width: var(--label-w); flex-shrink: 0; background: var(--surface); border-right: 1px solid var(--border); overflow: hidden; }}
    #label-header {{ height: var(--header-h); border-bottom: 1px solid var(--border); display: flex; align-items: flex-end; padding: 4px 8px; font-size: 11px; color: var(--text-dim); }}
    .machine-label {{ height: var(--row-h); display: flex; align-items: center; padding: 0 8px; font-size: 12px; border-bottom: 1px solid var(--border); cursor: default; user-select: none; }}
    .machine-label:hover {{ background: var(--surface2); }}
    .machine-label .util {{ margin-left: auto; font-size: 10px; color: var(--text-dim); }}
    .util-high {{ color: #f87171 !important; }}
    .util-med  {{ color: #fbbf24 !important; }}
    .util-ok   {{ color: #4ade80 !important; }}

    #chart-col {{ flex: 1; overflow: auto; position: relative; }}
    #time-header {{ height: var(--header-h); position: sticky; top: 0; z-index: 10; background: var(--surface); border-bottom: 1px solid var(--border); }}
    #time-ruler {{ position: relative; height: 100%; }}
    .tick {{ position: absolute; top: 0; height: 100%; border-left: 1px solid var(--border); }}
    .tick-label {{ position: absolute; bottom: 4px; font-size: 10px; color: var(--text-dim); white-space: nowrap; transform: translateX(-50%); }}
    .tick-day {{ border-left-color: #444; }}
    .tick-label-day {{ color: #aaa; font-weight: 600; }}

    #gantt-body {{ position: relative; }}
    .row {{ height: var(--row-h); border-bottom: 1px solid var(--border); position: relative; }}
    .row:nth-child(even) {{ background: rgba(255,255,255,0.02); }}
    .bar {{ position: absolute; top: 4px; height: calc(var(--row-h) - 8px); border-radius: 3px; cursor: pointer; transition: opacity 0.15s; overflow: hidden; display: flex; align-items: center; }}
    .bar:hover {{ z-index: 20; outline: 2px solid white; }}
    .bar.filtered {{ opacity: 0.12 !important; }}
    .bar-setup {{ opacity: var(--setup-opacity); border-radius: 3px 0 0 3px; }}
    .bar-prod  {{ border-radius: 0 3px 3px 0; }}
    .bar-label {{ font-size: 10px; color: rgba(255,255,255,0.9); padding: 0 4px; white-space: nowrap; overflow: hidden; font-weight: 500; }}
    .deadline-line {{ position: absolute; top: 0; width: 2px; background: var(--accent); opacity: 0.7; pointer-events: none; z-index: 5; }}
    .deadline-line.retard {{ opacity: 1; background: #ff4444; box-shadow: 0 0 6px #ff444488; }}
    .now-line {{ position: absolute; top: 0; width: 2px; background: #22d3ee; opacity: 0.8; pointer-events: none; z-index: 6; }}

    /* ── Tooltip ── */
    #tooltip {{ position: fixed; background: #0f172a; border: 1px solid var(--accent); border-radius: 6px; padding: 10px 14px; font-size: 12px; pointer-events: none; z-index: 1000; display: none; max-width: 280px; box-shadow: 0 4px 20px rgba(0,0,0,0.6); }}
    #tooltip .tt-title {{ font-weight: 700; color: #7dd3fc; margin-bottom: 6px; }}
    #tooltip .tt-row {{ display: flex; justify-content: space-between; gap: 12px; margin: 2px 0; }}
    #tooltip .tt-key {{ color: var(--text-dim); }}
    #tooltip .tt-val {{ font-weight: 600; }}
    #tooltip .tt-retard {{ color: var(--accent); font-weight: 700; margin-top: 6px; }}

    /* ── Légende OF ── */
    #legend {{ background: var(--surface); border-top: 1px solid var(--border); padding: 8px 16px; display: flex; flex-wrap: wrap; gap: 8px; flex-shrink: 0; max-height: 80px; overflow-y: auto; }}
    .leg-item {{ display: flex; align-items: center; gap: 5px; cursor: pointer; padding: 3px 8px; border-radius: 4px; border: 1px solid transparent; font-size: 11px; transition: border-color 0.15s; }}
    .leg-item:hover {{ border-color: var(--border); }}
    .leg-item.active {{ border-color: white; }}
    .leg-color {{ width: 12px; height: 12px; border-radius: 2px; flex-shrink: 0; }}

    /* ── Non planifiées ── */
    #non-planif {{ background: #1a0a0a; border-top: 2px solid var(--accent); padding: 8px 16px; flex-shrink: 0; display: none; }}
    #non-planif h3 {{ color: var(--accent); font-size: 12px; margin-bottom: 6px; }}
    #non-planif .np-list {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .np-item {{ background: rgba(233,69,96,0.15); border: 1px solid var(--accent); padding: 2px 8px; border-radius: 3px; font-size: 11px; }}
  </style>
</head>
<body>
<div id="app">

  <!-- Topbar -->
  <div id="topbar">
    <h1>🏭 {titre}</h1>
    <div class="kpi">Makespan <span id="mk"></span></div>
    <div class="kpi" id="kpi-retard">OF en retard <span id="kpi-retard-val"></span></div>
    <div class="kpi">Calcul <span id="kpi-calcul"></span></div>
    <div class="kpi">Stratégie <span id="kpi-strat"></span></div>
    <div id="controls">
      <button onclick="zoom(0.7)">🔍 −</button>
      <button onclick="zoom(1.4)">🔍 +</button>
      <button onclick="resetZoom()">↺ Reset</button>
      <button onclick="toggleVue()">⇄ Vue</button>
    </div>
  </div>

  <!-- Gantt principal -->
  <div id="gantt-wrap">
    <div id="label-col">
      <div id="label-header">Machine / Util.</div>
      <div id="label-body"></div>
    </div>
    <div id="chart-col">
      <div id="time-header"><div id="time-ruler"></div></div>
      <div id="gantt-body"></div>
    </div>
  </div>

  <!-- Légende OF -->
  <div id="legend"></div>

  <!-- Non planifiées -->
  <div id="non-planif">
    <h3>⚠️ Tâches non planifiées</h3>
    <div class="np-list" id="np-list"></div>
  </div>

</div>

<!-- Tooltip -->
<div id="tooltip"></div>

<script>
// ── Données injectées depuis Python ───────────────────────────
const TASKS     = {json.dumps(tasks_data, ensure_ascii=False)};
const MACHINES  = {json.dumps(machines, ensure_ascii=False)};
const TAUX      = {json.dumps(taux, ensure_ascii=False)};
const NON_PLAN  = {json.dumps(non_plan_data, ensure_ascii=False)};
const SUMMARY   = {json.dumps(summary, ensure_ascii=False)};
const OF_IDS    = {json.dumps(of_ids, ensure_ascii=False)};
const PALETTE   = {json.dumps(palette, ensure_ascii=False)};

// ── État ──────────────────────────────────────────────────────
let pxPerMin   = 0.4;      // échelle initiale
let activeOF   = new Set(OF_IDS);  // tous actifs
let tMin       = new Date(SUMMARY.t_min);
let tMax       = new Date(SUMMARY.t_max);
const dureeTotMin = (tMax - tMin) / 60000;

// ── Init ──────────────────────────────────────────────────────
window.addEventListener('DOMContentLoaded', () => {{
  // KPIs
  document.getElementById('mk').textContent =
    SUMMARY.makespan_h + 'h';
  const kpiRet = document.getElementById('kpi-retard');
  document.getElementById('kpi-retard-val').textContent = SUMMARY.of_en_retard;
  if (SUMMARY.of_en_retard > 0) kpiRet.classList.add('warn');
  document.getElementById('kpi-calcul').textContent  = SUMMARY.calcul_ms + ' ms';
  document.getElementById('kpi-strat').textContent   = SUMMARY.strategie;

  buildLegend();
  buildNonPlanif();
  render();
}});

// ── Légende OF ────────────────────────────────────────────────
function buildLegend() {{
  const leg = document.getElementById('legend');
  OF_IDS.forEach(oid => {{
    const div = document.createElement('div');
    div.className = 'leg-item active';
    div.dataset.of = oid;
    div.innerHTML = `<div class="leg-color" style="background:${{PALETTE[oid]}}"></div>${{oid}}`;
    div.onclick = () => toggleFilter(oid, div);
    leg.appendChild(div);
  }});
}}

function toggleFilter(oid, el) {{
  if (activeOF.has(oid)) {{
    activeOF.delete(oid);
    el.classList.remove('active');
  }} else {{
    activeOF.add(oid);
    el.classList.add('active');
  }}
  document.querySelectorAll('.bar').forEach(b => {{
    const filtered = !activeOF.has(b.dataset.of);
    b.classList.toggle('filtered', filtered);
  }});
}}

// ── Non planifiées ────────────────────────────────────────────
function buildNonPlanif() {{
  if (NON_PLAN.length === 0) return;
  const sec = document.getElementById('non-planif');
  sec.style.display = 'block';
  const list = document.getElementById('np-list');
  NON_PLAN.forEach(t => {{
    const d = document.createElement('div');
    d.className = 'np-item';
    d.textContent = `${{t.of_id}} OP${{String(t.op).padStart(2,'0')}} ${{t.nom_op}}`;
    list.appendChild(d);
  }});
}}

// ── Rendu principal ───────────────────────────────────────────
function render() {{
  const totalW = Math.round(dureeTotMin * pxPerMin);
  renderLabels();
  renderRuler(totalW);
  renderBars(totalW);
}}

function renderLabels() {{
  const body = document.getElementById('label-body');
  body.innerHTML = '';
  MACHINES.forEach(mid => {{
    const div = document.createElement('div');
    div.className = 'machine-label';
    const tx = TAUX[mid] || 0;
    const cls = tx >= 80 ? 'util-high' : tx >= 50 ? 'util-med' : 'util-ok';
    div.innerHTML = `<span>${{mid}}</span><span class="util ${{cls}}">${{tx.toFixed(1)}}%</span>`;
    body.appendChild(div);
  }});
}}

function renderRuler(totalW) {{
  const ruler = document.getElementById('time-ruler');
  ruler.style.width = totalW + 'px';
  ruler.innerHTML = '';

  // Choisir un pas adapté
  const dureeTotH = dureeTotMin / 60;
  let pasH = dureeTotH <= 24 ? 1 : dureeTotH <= 72 ? 6 : dureeTotH <= 240 ? 24 : 48;

  let cur = new Date(tMin);
  // Aligner sur heure ronde
  cur.setMinutes(0, 0, 0);
  while (cur <= tMax) {{
    const elapsed = (cur - tMin) / 60000;
    const x = Math.round(elapsed * pxPerMin);
    if (x >= 0 && x <= totalW) {{
      const isDay = (cur.getHours() === 0);
      const tick = document.createElement('div');
      tick.className = 'tick' + (isDay ? ' tick-day' : '');
      tick.style.left = x + 'px';
      const label = document.createElement('div');
      label.className = 'tick-label' + (isDay ? ' tick-label-day' : '');
      label.style.left = x + 'px';
      const dh = (cur - tMin) / 3600000;
      label.textContent = dh < 48 ? cur.toLocaleTimeString('fr',{{hour:'2-digit',minute:'2-digit'}})
                                   : 'J+' + Math.floor(dh/24);
      ruler.appendChild(tick);
      ruler.appendChild(label);
    }}
    cur = new Date(cur.getTime() + pasH * 3600000);
  }}
}}

function renderBars(totalW) {{
  const body = document.getElementById('gantt-body');
  body.innerHTML = '';
  body.style.width  = totalW + 'px';
  body.style.height = (MACHINES.length * 36) + 'px';

  // Maintenant
  const now = new Date();
  if (now > tMin && now < tMax) {{
    const line = document.createElement('div');
    line.className = 'now-line';
    line.style.left   = Math.round((now - tMin) / 60000 * pxPerMin) + 'px';
    line.style.height = (MACHINES.length * 36) + 'px';
    body.appendChild(line);
  }}

  MACHINES.forEach((mid, rowIdx) => {{
    const row = document.createElement('div');
    row.className = 'row';
    row.style.width = totalW + 'px';

    // Tâches de cette machine
    const mTasks = TASKS.filter(t => t.machine === mid);

    // Deadlines distinctes sur cette machine
    const seenDeadlines = new Set();
    mTasks.forEach(t => {{
      if (t.deadline && !seenDeadlines.has(t.deadline)) {{
        seenDeadlines.add(t.deadline);
        const dl = new Date(t.deadline);
        const x = Math.round((dl - tMin) / 60000 * pxPerMin);
        if (x >= 0 && x <= totalW) {{
          const line = document.createElement('div');
          line.className = 'deadline-line' + (t.retard ? ' retard' : '');
          line.style.left   = x + 'px';
          line.style.height = '100%';
          line.title = 'Deadline ' + t.of_id + ' : ' + dl.toLocaleString('fr');
          row.appendChild(line);
        }}
      }}
    }});

    mTasks.forEach(t => {{
      const tDebut = new Date(t.debut);
      const tFin   = new Date(t.fin);
      const x = Math.round((tDebut - tMin) / 60000 * pxPerMin);
      const w = Math.max(2, Math.round((tFin - tDebut) / 60000 * pxPerMin));
      const col = t.color;

      if (t.setup_min > 0 && t.setup_fin) {{
        const tSetupFin = new Date(t.setup_fin);
        const ws = Math.max(1, Math.round((tSetupFin - tDebut) / 60000 * pxPerMin));
        const setup = document.createElement('div');
        setup.className = 'bar bar-setup';
        setup.style.cssText = `left:${{x}}px;width:${{ws}}px;background:${{col}};`;
        setup.dataset.of = t.of_id;
        row.appendChild(setup);
      }}

      const prod = document.createElement('div');
      const xProd = t.setup_fin
        ? Math.round((new Date(t.setup_fin) - tMin) / 60000 * pxPerMin)
        : x;
      const wProd = Math.max(2, x + w - xProd);
      prod.className = 'bar bar-prod' + (t.retard ? ' retard-bar' : '');
      prod.style.cssText = `left:${{xProd}}px;width:${{wProd}}px;background:${{col}};`;
      if (t.retard) prod.style.outline = '2px solid #ff4444';
      prod.dataset.of = t.of_id;

      // Label si barre assez large
      if (wProd > 40) {{
        const lbl = document.createElement('div');
        lbl.className = 'bar-label';
        lbl.textContent = t.of_id.replace('OF-','') + ' OP' + String(t.op).padStart(2,'0');
        prod.appendChild(lbl);
      }}

      // Tooltip
      prod.addEventListener('mouseenter', (e) => showTooltip(e, t));
      prod.addEventListener('mousemove',  (e) => moveTooltip(e));
      prod.addEventListener('mouseleave', hideTooltip);
      row.appendChild(prod);
    }});

    body.appendChild(row);
  }});
}}

// ── Tooltip ───────────────────────────────────────────────────
function showTooltip(e, t) {{
  const tt = document.getElementById('tooltip');
  const dl = t.deadline ? new Date(t.deadline) : null;
  const debut = new Date(t.debut);
  const fin   = new Date(t.fin);
  const fmt = dt => dt.toLocaleString('fr', {{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}});
  let retardStr = '';
  if (t.retard && dl) {{
    const retardMin = Math.round((fin - dl) / 60000);
    retardStr = `<div class="tt-retard">⚠️ RETARD : +${{Math.floor(retardMin/60)}}h${{String(retardMin%60).padStart(2,'0')}}min</div>`;
  }}
  tt.innerHTML = `
    <div class="tt-title">${{t.of_id}} — OP${{String(t.op).padStart(2,'0')}} ${{t.nom_op}}</div>
    <div class="tt-row"><span class="tt-key">Machine</span><span class="tt-val">${{t.machine}}</span></div>
    <div class="tt-row"><span class="tt-key">Début</span><span class="tt-val">${{fmt(debut)}}</span></div>
    <div class="tt-row"><span class="tt-key">Fin</span><span class="tt-val">${{fmt(fin)}}</span></div>
    <div class="tt-row"><span class="tt-key">Production</span><span class="tt-val">${{t.duree_min}}min</span></div>
    ${{t.setup_min > 0 ? `<div class="tt-row"><span class="tt-key">Setup</span><span class="tt-val">${{t.setup_min}}min</span></div>` : ''}}
    ${{dl ? `<div class="tt-row"><span class="tt-key">Deadline</span><span class="tt-val">${{fmt(dl)}}</span></div>` : ''}}
    ${{retardStr}}
  `;
  tt.style.display = 'block';
  moveTooltip(e);
}}

function moveTooltip(e) {{
  const tt = document.getElementById('tooltip');
  const x = e.clientX + 14;
  const y = e.clientY - 10;
  const maxX = window.innerWidth  - tt.offsetWidth  - 8;
  const maxY = window.innerHeight - tt.offsetHeight - 8;
  tt.style.left = Math.min(x, maxX) + 'px';
  tt.style.top  = Math.min(y, maxY) + 'px';
}}

function hideTooltip() {{
  document.getElementById('tooltip').style.display = 'none';
}}

// ── Zoom ─────────────────────────────────────────────────────
function zoom(factor) {{
  pxPerMin = Math.max(0.05, Math.min(20, pxPerMin * factor));
  render();
}}

function resetZoom() {{
  // Adapter à la largeur de la fenêtre
  const colW = document.getElementById('chart-col').clientWidth;
  pxPerMin = colW / dureeTotMin;
  render();
}}

function toggleVue() {{
  // Placeholder — pourrait basculer par OF
}}

// ── Resize ────────────────────────────────────────────────────
window.addEventListener('resize', () => render());

// ── Scroll sync label / chart ─────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {{
  const chart = document.getElementById('chart-col');
  const labels = document.getElementById('label-col');
  chart.addEventListener('scroll', () => {{
    labels.scrollTop = chart.scrollTop;
  }});
  resetZoom();
}});
</script>
</body>
</html>"""

    # Écrire le fichier
    with open(fichier_sortie, "w", encoding="utf-8") as f:
        f.write(html)

    abs_path = os.path.abspath(fichier_sortie)
    print(f"  📊 Gantt HTML généré : {abs_path}")
    print(f"     {len(planifiees)} tâches planifiées / {len(non_plan)} non planifiées")
    print(f"     {len(machines)} machines / {len(of_ids)} OF")
    return abs_path


# ══════════════════════════════════════════════════════════════
# 3. PLANNING DÉTAILLÉ TEXTE
# ══════════════════════════════════════════════════════════════

def afficher_planning_detaille(resultat: ResultatPlanning):
    """Affiche le planning tâche par tâche avec tous les détails."""
    print(f"\n{'═'*80}")
    print(f"  PLANNING DÉTAILLÉ")
    print(f"{'═'*80}")

    planifiees = [t for t in resultat.taches if t.debut_planifie]
    non_plan   = [t for t in resultat.taches if not t.debut_planifie]

    par_machine = resultat.taches_par_machine()
    for machine_id, taches in sorted(par_machine.items()):
        taux = resultat.taux_utilisation_machines.get(machine_id, 0)
        print(f"\n  🔩 {machine_id:<14}  utilisation: {taux:.1f}%")
        print(f"  {'─'*76}")
        for t in sorted(taches, key=lambda x: x.debut_planifie or datetime.max):
            retard_str = ""
            if t.deadline and t.fin_planifiee and t.fin_planifiee > t.deadline:
                retard = int((t.fin_planifiee - t.deadline).total_seconds() / 60)
                retard_str = f"  ⚠️ RETARD +{retard//60}h{retard%60:02d}m"
            setup_str = f" +{t.setup_min}s" if t.setup_min else ""
            print(
                f"    {t.debut_planifie.strftime('%d/%m %H:%M')} → "
                f"{t.fin_planifiee.strftime('%d/%m %H:%M')}  "
                f"{t.of_id:<12} "
                f"OP{t.numero_operation:02d} {t.nom_operation:<22} "
                f"({t.duree_min}min{setup_str})"
                f"{retard_str}"
            )

    if non_plan:
        print(f"\n  ⚠️  TÂCHES NON PLANIFIÉES ({len(non_plan)}) :")
        by_of: dict[str, list] = {}
        for t in non_plan:
            by_of.setdefault(t.of_id, []).append(t)
        for oid, taches in sorted(by_of.items()):
            ops = ", ".join(f"OP{t.numero_operation:02d} {t.nom_operation}" for t in taches)
            print(f"     {oid:<12} → {ops}")

    print(f"\n{'═'*80}\n")