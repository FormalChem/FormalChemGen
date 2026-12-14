"""Offline replay of typed proposals and immutable-statement proof repair."""
import json
from pathlib import Path
import tempfile

import formalchemgen as f
from benchmarks.v1_kernel_security_benchmark import benchmark_cli, check


def replay(root):
    catalog = f.load_default_catalog()
    seed = f.seed_system("diffusion", "transport", {"law": catalog.get("stokes_einstein")})
    parent = seed.canonical_sha256()
    plan = dict(op="seq", parent=parent, morphism="fick_slab_flux",
                wire=["law", "diffusivity", "$new", "diffusivity"])
    budget = f.DiscoveryBudget(max_rounds=1)
    def propose(response):
        return f.LLMProposer(f.ReplayLLMClient([response]), catalog)
    expected = f.seq(seed, f.seed_system("flux", "transport", {"fick_slab_flux": catalog.get("fick_slab_flux")}))
    run = f.run_discovery((seed,), catalog, proposer=propose(json.dumps([plan])), budget=budget, formalchem_root=root)
    check(run.cert_verified_count == 2 and any(c.structural_sha256 == expected.structural_sha256()
          and c.cert_status == f.STATUS_CERT_VERIFIED for c in run.candidates), run)
    yield "cross-domain replay entered discovery and passed Lean"
    for label, response in (("unknown operation", json.dumps([dict(plan, op="shell")])),
                            ("incompatible port", json.dumps([dict(plan, wire=["law", "diffusivity", "$new", "drop"])])),
                            ("invalid JSON", "not JSON")):
        check(not propose(response).propose((seed,), catalog, frozenset(), budget), label)
        yield label + " discarded"
    ob = f.ProofObligation("identity", "identityLaw", f.LeanBinOp("=", f.LeanRat(1), f.LeanRat(1)),
                           "emergent_ref", "identity", ())
    bundle = f.ProofBundle("Replay", (ob,))
    initial = "import ReplayStatement\ntheorem identityLaw : identityLaw_stmt := by sorry\n"
    repaired = initial.replace("by sorry", "by rfl")
    for label, response in (("one-step repair", repaired), ("sorry", initial), ("macro", repaired + "macro\n")):
        report = f.run_proof_repair_loop(bundle, initial, f.LLMProofRepairer(f.ReplayLLMClient([response])),
                                         max_attempts=1, formalchem_root=root)
        check((report.status == f.STATUS_REPAIR_VERIFIED) == (label == "one-step repair")
              and len(report.attempts) == 2, report)
        yield label
    seed = f.seed_system("replay", "open", {})
    prefix = "M" + seed.canonical_sha256()[:12]
    options = dict(extra_obligations_fn=lambda system: (ob,), formalchem_root=root,
                   budget=f.DiscoveryBudget(max_rounds=0, max_repair_attempts=1))
    pending = f.run_discovery((seed,), catalog, **options)
    check(not pending.pareto_front and pending.candidates[0].cert_status == f.STATUS_CERT_NOT_PROVED, pending)
    yield "unproved obligation excluded from Pareto front"
    strategy = f.LLMProofRepairer(f.ReplayLLMClient([repaired.replace("ReplayStatement", prefix+"Statement")]))
    proven = f.run_discovery((seed,), catalog, proof_strategy=strategy, **options)
    check(proven.cert_verified_count == 1 and proven.pareto_front == (seed.canonical_sha256(),), proven)
    yield "discovery admits repaired candidate after kernel verification"
    with tempfile.TemporaryDirectory() as tmp:
        class ChangedStatement(f.ReplayLLMClient):
            def complete(self, *args):
                with (Path(tmp) / "ReplayStatement.lean").open("ab") as stream:
                    stream.write(b" ")
                return super().complete(*args)
        report = f.run_proof_repair_loop(bundle, initial, f.LLMProofRepairer(ChangedStatement([repaired])),
                                         work_dir=tmp, formalchem_root=root, max_attempts=1)
        check(report.status == f.STATUS_REPAIR_TAMPER_REJECTED, report)
        yield "statement mutation rejected"


if __name__ == "__main__":
    benchmark_cli(replay)
