"""
solver/gantt.py
Affichage du planning sous forme de Gantt textuel dans le terminal.
"""

from __future__ import annotations
from datetime import datetime, timedelta
from .structures import ResultatPlanning, StatutTache


def afficher_gantt(
    resultat: ResultatPlanning,
    largeur: int = 72,
    par: str = "machine",   # "machine" ou "of"
):
    """
    Affiche un diagramme de Gantt textuel.

    Exemple :
      FR-01  |██░░░░░░[OF-001]████████░░[OF-003]|
      FR-02  |░░░░████████[OF-002]░░░░░░░░░░░░░|
      TO-01  |░░░░░░░░░░░░████[OF-001]████[OF-003]|
    """
    planifiees = [t for t in resultat.taches if t.statut == StatutTache.PLANIFIEE]
    if not planifiees:
        print("  Aucune tâche planifiée à afficher.")
        return

    t_min = min(t.debut_planifie for t in planifiees)
    t_max = max(t.fin_planifiee  for t in planifiees)
    duree_totale = (t_max - t_min).total_seconds() / 60

    if duree_totale == 0:
        return

    # Palette de symboles par OF
    symboles = ["█", "▓", "▒", "░", "■", "□", "▪", "▫"]
    couleurs_of: dict[str, str] = {}
    for i, of_id in enumerate(sorted(set(t.of_id for t in planifiees))):
        couleurs_of[of_id] = symboles[i % len(symboles)]

    print(f"\n{'═'*76}")
    print(f"  DIAGRAMME DE GANTT — {t_min.strftime('%d/%m %H:%M')} "
          f"→ {t_max.strftime('%d/%m %H:%M')}")
    print(f"  Légende : ", end="")
    for of_id, sym in couleurs_of.items():
        print(f"  {sym}{sym} {of_id}", end="")
    print()
    print(f"{'═'*76}")

    if par == "machine":
        groupes = resultat.taches_par_machine()
        label_fn = lambda mid: mid
    else:
        groupes = resultat.taches_par_of()
        label_fn = lambda oid: oid

    for groupe_id, taches_groupe in sorted(groupes.items()):
        taches_groupe = [t for t in taches_groupe
                         if t.statut == StatutTache.PLANIFIEE]
        if not taches_groupe:
            continue

        # Construire la ligne Gantt
        barre = [" "] * largeur

        for tache in taches_groupe:
            pos_debut = int(
                (tache.debut_planifie - t_min).total_seconds() / 60
                / duree_totale * largeur
            )
            pos_fin = int(
                (tache.fin_planifiee - t_min).total_seconds() / 60
                / duree_totale * largeur
            )
            pos_fin = max(pos_fin, pos_debut + 1)
            sym = couleurs_of.get(tache.of_id, "?")

            for i in range(pos_debut, min(pos_fin, largeur)):
                barre[i] = sym

            # Placer le label au centre si assez de place
            label = f"[{tache.of_id[-3:]}op{tache.numero_operation:02d}]"
            centre = (pos_debut + pos_fin) // 2
            debut_label = centre - len(label) // 2
            for j, c in enumerate(label):
                idx = debut_label + j
                if 0 <= idx < largeur and barre[idx] != " ":
                    barre[idx] = c

        ligne = "".join(barre)
        label_col = f"{groupe_id:<8}"
        print(f"  {label_col} |{ligne}|")

    # Axe temporel
    print(f"  {'':8} |", end="")
    nb_marks = 5
    for i in range(nb_marks + 1):
        pos = int(i / nb_marks * largeur)
        dt = t_min + timedelta(minutes=i / nb_marks * duree_totale)
        mark = dt.strftime('%H:%M')
        if i == 0:
            print(mark, end="")
        elif i == nb_marks:
            padding = largeur - pos - len(mark) + 1
            print(" " * max(0, padding) + mark, end="")
        else:
            gap = pos - (int((i-1)/nb_marks * largeur) + 5)
            print(" " * max(0, gap) + mark, end="")

    print("|")
    print(f"{'═'*76}\n")


def afficher_planning_detaille(resultat: ResultatPlanning):
    """Affiche le planning tâche par tâche avec tous les détails."""
    print(f"\n{'═'*76}")
    print(f"  PLANNING DÉTAILLÉ")
    print(f"{'═'*76}")

    par_machine = resultat.taches_par_machine()
    for machine_id, taches in sorted(par_machine.items()):
        print(f"\n  🔩 {machine_id}")
        print(f"  {'─'*70}")
        for t in taches:
            retard_str = ""
            if t.deadline and t.fin_planifiee and t.fin_planifiee > t.deadline:
                retard = int((t.fin_planifiee - t.deadline).total_seconds() / 60)
                retard_str = f"  ⚠️  RETARD {retard}min"

            print(
                f"    {t.debut_planifie.strftime('%d/%m %H:%M')} → "
                f"{t.fin_planifiee.strftime('%d/%m %H:%M')}  "
                f"{t.of_id:<18} "
                f"OP{t.numero_operation:02d} {t.nom_operation:<25} "
                f"({t.duree_min}+{t.setup_min}min)"
                f"{retard_str}"
            )
    print(f"{'═'*76}\n")
