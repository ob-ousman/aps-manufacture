"""
solver/cpsat/stub.py — Stub pur Python émulant OR-Tools CP-SAT.
API compatible drop-in avec ortools.sat.python.cp_model.
"""
from __future__ import annotations
import time
from typing import Optional

OPTIMAL    = 4
FEASIBLE   = 2
INFEASIBLE = 3
UNKNOWN    = 0

# ── helper universel ──────────────────────────────────────────
def _val(x) -> int:
    if x is None: return 0
    if isinstance(x, int): return x
    if isinstance(x, IntVar): return x._val if x._val is not None else x.lb
    if hasattr(x, "evaluate"): return x.evaluate()
    return int(x)

# ══════════════════════════════════════════════════════════════
# VARIABLES
# ══════════════════════════════════════════════════════════════
class IntVar:
    __slots__ = ("lb","ub","name","_val")
    def __init__(self, lb, ub, name):
        self.lb=lb; self.ub=ub; self.name=name; self._val=None
    def __repr__(self): return f"IntVar({self.name}={self._val})"
    def __hash__(self): return id(self)
    def __ge__(self, o): return _Cmp(self,">=",o)
    def __le__(self, o): return _Cmp(self,"<=",o)
    def __lt__(self, o): return _Cmp(self,"<", o)
    def __gt__(self, o): return _Cmp(self,">", o)
    def __eq__(self, o): return _Cmp(self,"==",o)
    def __ne__(self, o): return _Cmp(self,"!=",o)
    def __sub__(self, o): return _Expr(self,"-",o)
    def __add__(self, o): return _Expr(self,"+",o)
    def __rsub__(self, o): return _Expr(o,"-",self)
    def __radd__(self, o): return _Expr(o,"+",self)

class _Expr:
    __slots__ = ("lhs","op","rhs")
    def __init__(self,lhs,op,rhs): self.lhs=lhs; self.op=op; self.rhs=rhs
    def evaluate(self) -> int:
        l,r = _val(self.lhs), _val(self.rhs)
        return l-r if self.op=="-" else l+r
    def __ge__(self,o): return _Cmp(self,">=",o)
    def __le__(self,o): return _Cmp(self,"<=",o)
    def __eq__(self,o): return _Cmp(self,"==",o)
    def __hash__(self): return id(self)

class _Cmp:
    __slots__ = ("lhs","op","rhs")
    def __init__(self,lhs,op,rhs): self.lhs=lhs; self.op=op; self.rhs=rhs
    def holds(self) -> bool:
        l,r = _val(self.lhs), _val(self.rhs)
        return {">=":l>=r,"<=":l<=r,"<":l<r,">":l>r,"==":l==r,"!=":l!=r}.get(self.op,True)
    def propagate(self) -> bool:
        """Propage la contrainte lhs op rhs quand possible."""
        if self.op == ">=":
            # lhs >= rhs : forcer lhs à monter si besoin
            if not isinstance(self.lhs, IntVar): return False
            needed = _val(self.rhs)
            cur = self.lhs._val if self.lhs._val is not None else self.lhs.lb
            if cur < needed:
                self.lhs._val = needed
                return True
        elif self.op == "==":
            # Bidirectionnel : synchroniser lhs et rhs
            lv = self.lhs._val if isinstance(self.lhs, IntVar) else None
            rv = self.rhs._val  if isinstance(self.rhs,  IntVar) else None
            changed = False
            if lv is not None and isinstance(self.rhs, IntVar) and self.rhs._val != lv:
                self.rhs._val = lv; changed = True
            if rv is not None and isinstance(self.lhs, IntVar) and self.lhs._val != rv:
                self.lhs._val = rv; changed = True
            return changed
        elif self.op == "<=":
            # rhs >= lhs
            if not isinstance(self.rhs, IntVar): return False
            needed = _val(self.lhs)
            cur = self.rhs._val if self.rhs._val is not None else self.rhs.lb
            if cur < needed:
                self.rhs._val = needed
                return True
        return False

class IntervalVar:
    __slots__ = ("start","size","end","name","optional","presence")
    def __init__(self, start, size, end, name, optional=False, presence=None):
        self.start=start; self.size=size; self.end=end
        self.name=name; self.optional=optional; self.presence=presence
    def is_present(self) -> bool:
        if not self.optional: return True
        return bool(_val(self.presence)) if self.presence is not None else True
    def __repr__(self): return f"IV({self.name})"

# ── Expressions linéaires ─────────────────────────────────────
class _WeightedSumExpr:
    def __init__(self,v,c): self.v=v; self.c=c
    def evaluate(self): return sum(_val(x)*k for x,k in zip(self.v,self.c))

class _SumExpr:
    def __init__(self,v): self.v=v
    def evaluate(self): return sum(_val(x) for x in self.v)

class LinearExpr:
    @staticmethod
    def Sum(v): return _SumExpr(v)
    @staticmethod
    def WeightedSum(v,c): return _WeightedSumExpr(v,c)

# ── Contrainte conditionnelle ─────────────────────────────────
class _CC:
    def __init__(self, entry): self._e = entry
    def OnlyEnforceIf(self, bools) -> "_CC":
        self._e["conds"] = bools if isinstance(bools, list) else [bools]
        return self

# ══════════════════════════════════════════════════════════════
# MODÈLE
# ══════════════════════════════════════════════════════════════
class CpModel:
    def __init__(self):
        self._vars=[]; self._ivs=[]; self._cs=[]; self._obj=None

    def NewIntVar(self, lb, ub, name):
        v=IntVar(lb,ub,name); self._vars.append(v); return v
    def NewBoolVar(self, name):
        v=IntVar(0,1,name); self._vars.append(v); return v
    def NewConstant(self, val):
        v=IntVar(val,val,f"c{val}"); v._val=val; self._vars.append(v); return v

    def NewIntervalVar(self, s, sz, e, name):
        iv=IntervalVar(s,sz,e,name); self._ivs.append(iv)
        self._cs.append({"t":"link","s":s,"sz":sz,"e":e}); return iv
    def NewOptionalIntervalVar(self, s, sz, e, pres, name):
        iv=IntervalVar(s,sz,e,name,True,pres); self._ivs.append(iv)
        self._cs.append({"t":"link","s":s,"sz":sz,"e":e,"pres":pres}); return iv

    def Add(self, cmp):
        entry={"t":"cmp","expr":cmp}; self._cs.append(entry); return _CC(entry)
    def AddNoOverlap(self, ivs):
        self._cs.append({"t":"noo","ivs":list(ivs)}); return self
    def AddExactlyOne(self, bs):
        self._cs.append({"t":"eo","bs":list(bs)}); return self
    def AddBoolOr(self, bs):
        self._cs.append({"t":"bor","bs":list(bs)}); return self
    def Minimize(self, expr): self._obj={"d":"min","expr":expr}
    def Maximize(self, expr): self._obj={"d":"max","expr":expr}

# ── Paramètres ────────────────────────────────────────────────
class SatParameters:
    def __init__(self):
        self.max_time_in_seconds=30.0
        self.num_search_workers=1
        self.log_search_progress=False

# Alias de compatibilité
SolverParameters = SatParameters

class CpSolverSolutionCallback:
    def __init__(self): self._n=0
    def on_solution_callback(self): self._n+=1
    def solution_count(self): return self._n

# ═══════════════════════════════════════════════
# SOLVER
# ═══════════════════════════════════════════════
class CpSolver:
    def __init__(self):
        self.parameters=SatParameters()
        self._status=UNKNOWN; self._obj=0.0; self._wt=0.0

    def Solve(self, model, cb=None):
        t0=time.perf_counter()
        self._status=self._solve(model)
        self._wt=time.perf_counter()-t0
        return self._status

    def Value(self, v): return _val(v)
    def BooleanValue(self, v): return bool(_val(v))
    def ObjectiveValue(self): return self._obj
    def WallTime(self): return self._wt
    def StatusName(self, s):
        return {OPTIMAL:"OPTIMAL",FEASIBLE:"FEASIBLE",
                INFEASIBLE:"INFEASIBLE",UNKNOWN:"UNKNOWN"}.get(s,"?")

    # ─── algorithme principal ─────────────────────────────────
    def _solve(self, m: CpModel) -> int:
        # 1. Fixer les constantes (lb==ub)
        for v in m._vars:
            if v.lb==v.ub and v._val is None: v._val=v.lb

        # 2. PHASE CRITIQUE : assigner chaque tâche à UNE seule machine
        #    avant tout scheduling (résout les ExactlyOne)
        self._assign_machines(m)

        # 3. Initialiser les intervalles selon présent/absent
        self._init_intervals(m)

        # 4. Propagation initiale : liens s_opt==s + précédences
        self._propagate(m, 100)

        # 5. Scheduling itératif : no-overlap + propagation
        t_lim = time.perf_counter() + self.parameters.max_time_in_seconds * 0.8
        for _ in range(20):
            prev = self._snapshot(m)
            self._schedule_noo(m)
            self._propagate(m, 50)
            self._ls(m, t_lim)
            if self._snapshot(m) == prev:
                break

        # 6. Propagation finale
        self._propagate(m, 50)

        # 7. Calcul de l'objectif
        expr = m._obj["expr"] if m._obj else None
        if expr is not None:
            self._obj = float(expr.evaluate() if hasattr(expr,"evaluate") else _val(expr))
        return FEASIBLE

    # ─── Phase 2 : affectation machine (ExactlyOne) ───────────
    def _assign_machines(self, m: CpModel):
        """
        Pour chaque contrainte ExactlyOne (une tâche → une machine) :
          - Si déjà décidé, fixer les autres à 0.
          - Sinon, choisir la machine avec la charge la plus faible (greedy).

        Le suivi de charge est fait par groupe no-overlap (= proxy de machine),
        car chaque tâche a ses propres BoolVars distincts.
        """
        # Construire la map : id(BoolVar) → id(groupe no-overlap)
        # → permet de partager la charge entre les tâches d'une même machine
        bvar_to_noo: dict[int, int] = {}
        for c in m._cs:
            if c["t"] != "noo": continue
            noo_key = id(c)
            for iv in c["ivs"]:
                if iv.optional and iv.presence is not None:
                    bvar_to_noo[id(iv.presence)] = noo_key

        # Charge estimée par machine (indexée par id du groupe noo)
        machine_load: dict[int, int] = {}

        for c in m._cs:
            if c["t"] != "eo": continue
            bs = c["bs"]

            # Déjà décidé ?
            ones = [b for b in bs if b._val == 1]
            if ones:
                for b in bs:
                    if b._val is None: b._val = 0
                continue

            # Choisir la machine la moins chargée
            def load_of(b):
                noo_id = bvar_to_noo.get(id(b), id(b))
                return machine_load.get(noo_id, 0)

            best_b = min(bs, key=load_of)
            for b in bs:
                b._val = 1 if b is best_b else 0

            # Mettre à jour la charge de la machine choisie
            noo_id = bvar_to_noo.get(id(best_b), id(best_b))
            for iv in m._ivs:
                if iv.optional and iv.presence is best_b:
                    machine_load[noo_id] = machine_load.get(noo_id, 0) + iv.size.lb
                    break

    # ─── Phase 3 : initialisation des intervalles ─────────────
    def _init_intervals(self, m: CpModel):
        """Initialise les intervalles selon leur statut présent/absent."""
        for iv in m._ivs:
            sz = iv.size._val if iv.size._val is not None else iv.size.lb
            iv.size._val = sz
            if iv.is_present():
                if iv.start._val is None: iv.start._val = iv.start.lb
                if iv.end._val is None:   iv.end._val   = iv.start._val + sz
            else:
                # Absent : valeurs neutres (ne participent pas au no-overlap)
                if iv.start._val is None: iv.start._val = iv.start.lb
                if iv.end._val is None:   iv.end._val   = iv.start._val + sz

    # ─── Phase 5a : scheduling no-overlap greedy ──────────────
    def _schedule_noo(self, m: CpModel):
        """
        Pour chaque groupe no-overlap :
          1. Ne retenir que les intervalles présents
          2. Trier par (start.lb, valeur courante) — respecte la fenêtre au plus tôt
          3. Empiler séquentiellement sans chevauchement
        """
        for c in m._cs:
            if c["t"] != "noo": continue
            ivs = [iv for iv in c["ivs"] if iv.is_present()]
            if not ivs: continue
            ivs.sort(key=lambda iv: (iv.start.lb, iv.start._val or 0))
            cur = 0
            for iv in ivs:
                deb = max(cur, iv.start.lb, iv.start._val or 0)
                sz  = iv.size._val or iv.size.lb
                iv.start._val = deb
                iv.size._val  = sz
                iv.end._val   = deb + sz
                cur = iv.end._val

    # ─── Snapshot pour détecter la convergence ────────────────
    def _snapshot(self, m: CpModel):
        return tuple(v._val for v in m._vars)

    # ─── Propagation générale ─────────────────────────────────
    def _propagate(self, m: CpModel, max_iter: int):
        for _ in range(max_iter):
            changed = False
            for c in m._cs:
                t = c["t"]

                if t == "link":
                    pres = c.get("pres")
                    if pres is not None and _val(pres) == 0: continue
                    s,sz,e = c["s"],c["sz"],c["e"]
                    if s._val is not None and sz._val is not None:
                        ne = s._val + sz._val
                        if e._val != ne: e._val=ne; changed=True

                elif t == "cmp":
                    conds = c.get("conds", [])
                    if conds and not all(_val(b)==1 for b in conds): continue
                    expr = c["expr"]
                    if isinstance(expr, _Cmp) and expr.propagate(): changed=True

                elif t == "eo":
                    bs = c["bs"]
                    ones = [b for b in bs if b._val==1]
                    if len(ones)==1:
                        for b in bs:
                            if b._val is None: b._val=0; changed=True
                    elif not ones:
                        free = [b for b in bs if b._val is None]
                        if len(free)==1: free[0]._val=1; changed=True

            # No-overlap : résolution des chevauchements résiduels
            for c in m._cs:
                if c["t"] != "noo": continue
                ivs = sorted(
                    [iv for iv in c["ivs"] if iv.is_present() and iv.start._val is not None],
                    key=lambda iv: iv.start._val
                )
                for i in range(len(ivs)-1):
                    a,b = ivs[i], ivs[i+1]
                    if a.end._val is None or b.start._val is None: continue
                    if a.end._val > b.start._val:
                        d = a.end._val - b.start._val
                        b.start._val += d
                        b.end._val    = (b.end._val or b.start._val) + d
                        changed = True

            if not changed: break

    # ─── Phase 5b : local search 2-opt ────────────────────────
    def _ls(self, m: CpModel, t_lim: float):
        """2-opt local search sur chaque groupe no-overlap (présents seulement)."""
        for c in m._cs:
            if c["t"] != "noo": continue
            if time.perf_counter() > t_lim: break
            ivs = [iv for iv in c["ivs"]
                   if iv.is_present() and iv.start._val is not None]
            if len(ivs) < 2: continue
            improved, rounds = True, 0
            while improved and rounds < 40 and time.perf_counter() < t_lim:
                improved=False; rounds+=1
                ivs.sort(key=lambda iv: iv.start._val)
                for i in range(len(ivs)-1):
                    a,b = ivs[i], ivs[i+1]
                    score_before = max(a.end._val, b.end._val)
                    sa,ea,sza = a.start._val, a.end._val, a.size._val
                    sb,eb,szb = b.start._val, b.end._val, b.size._val
                    new_sb = max(a.start.lb, b.start.lb)
                    new_eb = new_sb + szb
                    new_sa = max(new_eb, a.start.lb)
                    new_ea = new_sa + sza
                    if max(new_ea, new_eb) < score_before:
                        b.start._val,b.end._val = new_sb,new_eb
                        a.start._val,a.end._val = new_sa,new_ea
                        improved=True
                    else:
                        a.start._val,a.end._val = sa,ea
                        b.start._val,b.end._val = sb,eb
