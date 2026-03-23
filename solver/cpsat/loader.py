"""
solver/cpsat/loader.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Chargeur automatique du backend CP-SAT.

Priorité :
  1. OR-Tools installé  → ortools.sat.python.cp_model
  2. Fallback           → solver.cpsat.stub (pur Python)

Usage dans tout le code :
  from solver.cpsat.loader import CpModel, CpSolver, OPTIMAL, FEASIBLE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

ORTOOLS_AVAILABLE = False
BACKEND = "stub"

try:
    from ortools.sat.python.cp_model import (   # type: ignore
        CpModel, CpSolver, CpSolverSolutionCallback,
        SatParameters, LinearExpr,
        OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN,
    )
    ORTOOLS_AVAILABLE = True
    BACKEND = "ortools"
    print("  ✅ Backend CP-SAT : OR-Tools (production)")

except ImportError as e:
    import sys
    print(f"  ⚠️  Erreur import OR-Tools: {e}", file=sys.stderr)
    from .stub_ortools import (
        CpModel, CpSolver, CpSolverSolutionCallback,
        SatParameters, LinearExpr,
        OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN,
    )
    BACKEND = "stub"
    print("  ℹ️  Backend CP-SAT : Stub Python (installe ortools pour la production)")

__all__ = [
    "CpModel", "CpSolver", "CpSolverSolutionCallback",
    "SatParameters", "LinearExpr",
    "OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN",
    "ORTOOLS_AVAILABLE", "BACKEND",
]
