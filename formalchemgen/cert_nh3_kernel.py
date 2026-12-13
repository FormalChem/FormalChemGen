"""Export closed proof terms for concrete joint tests and site equilibria."""
from fractions import Fraction as Q
from math import ceil

from .joint_falsification import EXCLUDED, YE_FEED, encode, problems, verify_tree
from .nh3_thermal_models import equilibrium_kp

_HEADER = """import Papers.NH3SynthesisDeepTheory.Statement

open Papers.NH3SynthesisDeepTheory
open Papers.NH3SynthesisDeepTheory.CertifiedIntervalKernel
  (Vec2 End2 box2 rhoD rowBound expandedBand separated)
open scoped NNReal

set_option autoImplicit false
set_option relaxedAutoImplicit false

"""

_CROSS = """
-- Translate signed rationals by the same offset before natural multiplication.
private theorem crossNat (a b : ℚ) (u d v e : ℕ) (offset : ℚ)
    (hd : 0 < d) (he : 0 < e)
    (ha : a = (u : ℚ) / d - offset) (hb : b = (v : ℚ) / e - offset)
    (hlt : u * e < v * d) : ratLT a b = true := by
  rw [ratLT_iff, ha, hb, sub_lt_sub_iff_right]
  apply (div_lt_div_iff₀ (by exact_mod_cast hd : (0 : ℚ) < d)
    (by exact_mod_cast he : (0 : ℚ) < e)).2
  exact_mod_cast hlt

"""


def _rat(x):
    x = Q(x)
    return f"({x.numerator} / {x.denominator})" if x.denominator != 1 else f"({x})"


def _interval(bounds):
    lo, hi = bounds
    return f"⟨{_rat(lo)}, {_rat(hi)}, by decide +kernel⟩"


def _vector(items):
    return "![" + ", ".join(items) + "]"


def _tree(node, targets):
    """Emit the dependent proof in preorder, matching successive tactic goals."""
    if "axis" in node:
        l, pl = _tree(node["left"], targets)
        r, pr = _tree(node["right"], targets)
        expr = f"(.split 0 {_rat(node['cut'])}\n    {l}\n    {r})"
        return expr, "  refine ⟨by decide +kernel, by decide +kernel, ?_, ?_⟩\n"+pl+pr

    j = node["observable_index"]
    lo, hi = map(Q, node["enclosure"])
    target = targets[j]
    if hi < target.lower:
        order, a, b = "inl", hi, target.lower
    else:
        order, a, b = "inr", target.upper, lo
    offset = max(0, ceil(-a))
    u, v = a+offset, b+offset
    args = f"{u.numerator} {u.denominator} {v.numerator} {v.denominator} {offset}"
    proof = f"""  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
    constructor <;> linarith
  · rw [separated, Bool.or_eq_true]
    apply Or.{order}
    apply crossNat _ _ {args} <;> decide +kernel
"""
    return f"(.leaf {j} {_interval((lo, hi))})", proof


def _exclusion(name, row, targets):
    is_ye = name == "YeBulk"
    k = len(targets)
    (domain,) = row["root_box"].values()
    # The ATP observation is one-sided. Intersect with its parameter range.
    obs = _vector(_interval((t.reported.lower, domain[1] if t.upper is None else t.reported.upper))
                  for t in targets)
    delta = _vector(_rat(t.delta) for t in targets)
    tree, proof = _tree(row["cert_tree"], targets)
    if is_ye:
        n, h, a = (Q(YE_FEED[k], 100000) for k in ("p_N2", "p_H2", "p_NH3"))
        ratio = a**2/(n*h**3*equilibrium_kp(YE_FEED["T_temp"]))
        shift = ratio/(1-ratio)
        parameters = (f"(s : ℝ) (hs : {_rat(shift.lower)} ≤ s ∧ s ≤ {_rat(shift.upper)})")
        info = """-- beta_H2 and gamma_NH3 at theta_H=1/2, a_HH=0. The variable x is a_TS.
-- Conditional on the Shomate enclosure for s = (Q/Kp)/(1-Q/Kp).
private noncomputable def model (s : ℝ) (x : Fin 1 → ℝ) : Fin 2 → ℝ :=
  ![-1 / 2 - x 0 / 8 + 3 * s, -2 * s]"""
        model = "(model s)"
        proof = proof.replace("    norm_num", "    obtain ⟨hlo, hhi⟩ := hs\n    norm_num")
    else:
        parameters = ""
        info = """-- H2 electron fraction, ATP/e (lower bound clipped to the root), HD/D2.
-- Uncoupled 6e comparator without a hydrogen branch or coupled isotope exchange.
private noncomputable def model (x : Fin 1 → ℝ) : Fin 3 → ℝ := ![0, x 0, 0]"""
        model = "model"
        proof = proof.replace("    constructor <;> linarith\n", "")
    return _HEADER + f"""namespace NH3Deep.{name}
{_CROSS}{info}

private def root : RatBox 1 := fun _ => {_interval(domain)}
private def obs : Fin {k} → RatInterval := {obs}
private def delta : Fin {k} → ℚ := {delta}
private theorem nonneg (j : Fin {k}) : 0 ≤ delta j := by fin_cases j <;> decide +kernel

private def coverTree : CertTree 1 {k} :=
  {tree}

theorem excluded {parameters} :
    ¬ ∃ x, InBox root x ∧ ∀ j,
      InInterval (expandedBand (obs j) (delta j) (nonneg j)) ({model} x j) := by
  apply joint_multi_observable_certTree_falsification coverTree root {model} obs delta nonneg
  unfold coverTree
{proof}
#print axioms excluded
end NH3Deep.{name}
"""


def export_certs(card, docs, legacy):
    sources = {}
    cases = {"ye2020_nilan_bulk_joint": ("weak_N_pure", "YeBulk"),
             "nitrogenase_femoco_joint": ("uncoupled_6e", "Nitrogenase")}
    for group, _, _, targets, models in problems(docs, legacy):
        if group not in cases:
            continue
        label, name = cases[group]
        entry = card["groups"][group]
        model, = [m for m in models if m.name == label]
        row, = [r for r in entry["results"] if r["model"] == label]
        if (row["verdict"] != EXCLUDED or row["root_box"] != encode(model.box)
                or entry["constraints"] != [t.record() for t in targets]
                or "axis" not in row["cert_tree"] or not verify_tree(model, targets, row["cert_tree"])):
            raise ValueError("no verified multibox exclusion")
        sources[name+".lean"] = _exclusion(name, row, targets)
    sources["Electride.lean"] = _electride(contraction_inputs())
    return sources


def contraction_inputs():
    """Kitano witness with p_NH3=0 and a_HH=0. Physical variables h,n.

    The activity factors are sqrt(K_H p_H2) and sqrt(K_N p_N2).
    Both residuals share the free-site fraction v=1-h-n.
    """
    return dict(m=(Q(19, 100), Q(1, 25)), D=(Q(1, 50), Q(1, 100)),
                J=((Q(5, 4), Q(1, 4)), (Q(1, 20), Q(21, 20))),
                Y=((Q(4, 5), 0), (0, Q(20, 21))),
                F_m=(Q(-1, 400), Q(3, 2000)), q=Q(1, 10))


def verify_contraction(data):
    """Check both weighted row bounds and strict Krawczyk inclusion."""
    try:
        m, D, J, Y, f, q = (data[k] for k in ("m", "D", "J", "Y", "F_m", "q"))
        if not (0 <= q < 1 and min(D) > 0 and Y[0][0]*Y[1][1] != Y[0][1]*Y[1][0]):
            return False
        indices = range(2)
        for i, a in enumerate((Q(1, 4), Q(1, 20))):
            if any(J[i][j] != int(i == j)+a for j in indices) or f[i] != m[i]-a*(1-sum(m)):
                return False
            r = sum(abs(int(i == j)-sum(Y[i][k]*J[k][j] for k in indices))*D[j]
                    for j in indices)
            offset = abs(sum(Y[i][k]*f[k] for k in indices))
            if r > q*D[i] or offset+r >= D[i]:
                return False
        return True
    except (KeyError, IndexError, TypeError, ArithmeticError):
        return False


def _electride(data):
    if not verify_contraction(data):
        raise ValueError("invalid physical contraction inputs")

    def vec(key):
        return _vector(map(_rat, data[key]))

    def matrix(key):
        return _vector(_vector(map(_rat, row)) for row in data[key])

    return _HEADER + f"""namespace NH3Deep.Electride
noncomputable section

-- v0.4 electride at 0.75 bar H2, 0.25 bar N2, K_H=1/12, K_N=1/100.
-- With ideal adsorption and no product, the two balances are affine.
private def m : Vec2 := {vec("m")}
private def D : Vec2 := {vec("D")}
private def q : ℝ≥0 := ⟨{_rat(data["q"])}, by norm_num⟩
private def linear (a : Fin 2 → Vec2) : End2 :=
  ContinuousLinearMap.pi fun i =>
    a i 0 • ContinuousLinearMap.proj 0 + a i 1 • ContinuousLinearMap.proj 1
private def J : End2 := linear {matrix("J")}
private def Y : End2 := linear {matrix("Y")}
private def F (x : Vec2) : Vec2 := J x - ![1 / 4, 1 / 20]

theorem physical_residual (x : Vec2) :
    F x = ![x 0 - (1 - x 0 - x 1) / 4, x 1 - (1 - x 0 - x 1) / 20] := by
  ext i
  fin_cases i <;> norm_num [F, J, linear] <;> ring

theorem residual_at_center : F m = {vec("F_m")} := by
  ext i
  fin_cases i <;> norm_num [F, J, linear, m]

theorem unique_site_root : ∃! x, x ∈ box2 m D ∧ F x = 0 := by
  apply krawczyk_2d_normalized_contraction_sound F (fun _ => J) m D Y q
  · intro i
    fin_cases i <;> norm_num [D]
  · intro x y h
    ext i
    have hi := congrFun h i
    fin_cases i <;> norm_num [Y, linear] at hi ⊢ <;> linarith
  · change ({_rat(data["q"])} : ℝ) < 1
    norm_num
  · intro x _
    exact J.hasFDerivAt.sub_const _
  · intro x hx i
    have h₀ := abs_le.mp (hx 0)
    have h₁ := abs_le.mp (hx 1)
    apply abs_le.mpr
    simp only [physical_residual]
    fin_cases i <;> norm_num [linear, Y, D, m, Matrix.vecHead, Matrix.vecTail] at h₀ h₁ ⊢ <;>
      constructor <;> linarith
  · intro x _
    norm_num [rhoD, rowBound, Fin.sum_univ_two, LinearMap.toMatrix'_apply,
      J, Y, linear, D, Pi.single_apply]
    change (1 / 10 : ℝ) ≤ {_rat(data["q"])}
    norm_num

-- K_cage * sqrt(K_H p_H2) = 1 for the same witness.
theorem unique_cage_root : ∃! z : ℝ, z ∈ Set.Icc (0 : ℝ) 1 ∧ 2 * z - 1 = 0 := by
  apply krawczyk_1d_root_exists_unique (fun z => 2 * z - 1) (fun _ => 2) 0 1 (1/2) 0
  · norm_num
  · norm_num
  · norm_num
  · intro x _
    simpa using (((hasDerivWithinAt_id x (Set.Icc (0 : ℝ) 1)).const_mul 2).sub_const 1)
  · intro x _
    change 0 ≤ x - 1 / 2 * (2 * x - 1) ∧ x - 1 / 2 * (2 * x - 1) ≤ 1
    constructor <;> linarith
  · intro x _
    norm_num

#print axioms physical_residual
#print axioms residual_at_center
#print axioms unique_site_root
#print axioms unique_cage_root
end
end NH3Deep.Electride
"""
