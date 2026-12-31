"""Verify and summarize a complete controlled run. The family is the main unit."""
import csv
import hashlib
import json
import statistics
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path

PROTOCOL = Path(__file__).with_name("pilot_protocol.json")
PRIMITIVES = ("keep", "suffix", "local", "full", "direct", "spot")
SOURCES = ("synthetic",)*4 + ("bike",)*4 + ("retail",)*2 + ("air",)*2


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def tied(costs, epsilon):
    best = min(costs.values())
    return sorted(n for n, c in costs.items() if c <= best*(1+epsilon))


def analyze(folder):
    cfg = json.loads(PROTOCOL.read_bytes())
    settings = cfg["controlled"]
    manifest = json.loads((folder / "manifest.json").read_bytes())
    protocol_hash = hashlib.sha256(PROTOCOL.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    # The first run retained a trailing blank in the schema prompt. Permit
    # exactly that archived version if the full numerical design is unchanged.
    prior = folder / "pilot_protocol.json"
    if manifest["protocol"] != protocol_hash and prior.exists():
        original = json.loads(prior.read_bytes())
        old = original["natural"].pop("schema")
        original["natural"].update(schema_prompt=old, schema=cfg["natural"]["schema"])
        if original == cfg:
            protocol_hash = hashlib.sha256(prior.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if manifest["protocol"] != protocol_hash or manifest["source"] != cfg["source"]:
        raise ValueError("wrong configuration or source")
    outputs = json.loads((folder / "deliveries.json").read_bytes())
    if not all(hashlib.sha256(canonical(obj)).hexdigest() == k for k, obj in outputs.items()):
        raise ValueError("delivery digest mismatch")
    families = [f"D{i:02}" for i in range(1, settings["families"]+1)]
    states, arms = settings["states"], settings["actions"]
    cells = list(product(families, states, (0, 1)))
    observed = defaultdict(dict)
    failed = []
    with (folder / "trials.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            fid, state, side = r["family"], r["state"], int(r["side"])
            key = (fid, state, side, r["arm"])
            rep = int(r["rep"])
            if rep in observed[key] or int(r["wall_ns"]) <= 0:
                raise ValueError("duplicate or invalid observation")
            if r["error"]:
                failed.append(r)
            else:
                actual = canonical(outputs[r["digest"]])
                ref = canonical(manifest["families"][fid]["reference"][side])
                if (actual == ref) != bool(int(r["correct"])) or len(actual) != int(r["output_bytes"]):
                    raise ValueError("inconsistent external grade")
            observed[key][rep] = r
    if set(observed) != set(product(families, states, (0, 1), arms)):
        raise ValueError("incomplete design")
    cost, first, correct, digest = {}, {}, {}, {}
    for key, by_rep in observed.items():
        if set(by_rep) != set(range(settings["warm"]+1)):
            raise ValueError("missing repeat")
        first[key] = int(by_rep[0]["wall_ns"])
        warm = [r for i, r in by_rep.items() if i]
        cost[key] = statistics.median(int(r["wall_ns"]) for r in warm)
        correct[key] = all(int(r["correct"]) == 1 and not r["error"] for r in warm)
        digest[key] = {r["digest"] for r in warm}
    if len(manifest["checkpoints"]) != len(cells)//2:
        raise ValueError("missing checkpoints")
    def time_for(cell, arm):
        return cost[(*cell, arm)]
    def good(cell, arm):
        return correct[(*cell, arm)]
    def best(cell, actions=PRIMITIVES):
        return {arm: time_for(cell, arm) for arm in actions if good(cell, arm)}
    def oracle(cell, actions=PRIMITIVES):
        return min(best(cell, actions).values())
    def margin(subset, arm):
        if not subset:
            return None
        return 1-sum(oracle(c) for c in subset)/sum(time_for(c, arm) for c in subset)
    if any(not best(c) for c in cells):
        raise ValueError("a cell has no valid action, stop the gate")
    by_arm = {}
    for arm in arms:
        common = [c for c in cells if good(c, arm)]
        by_arm[arm] = dict(correct=len(common), missed=len(cells)-len(common),
            warm_ns=sum(time_for(c, arm) for c in cells),
            first_ns=sum(first[(*c, arm)] for c in cells),
            common_margin=margin(common, arm),
            wrong_ns=sum(time_for(c, arm) for c in cells if not good(c, arm)),
            wrong_cells=["/".join(map(str, c)) for c in cells if not good(c, arm)])
    eligible = [a for a, r in by_arm.items() if not r["missed"]]
    if not eligible:
        raise ValueError("no fully correct comparator")
    comparator = min(eligible, key=lambda a: by_arm[a]["warm_ns"])
    def per_family(arm):
        return {f: margin([c for c in cells if c[0] == f], arm) for f in families}
    by_family = per_family(comparator)
    savings = statistics.mean(by_family.values())
    sources = {s: [f for f, label in zip(families, SOURCES) if s == label] for s in sorted(set(SOURCES))}
    source_savings = {s: margin([c for c in cells if c[0] in group], comparator)
                      for s, group in sources.items()}
    def switches(arms_used, eps):
        pairs = {}
        for f, s in product(families, states):
            a, b = [tied(best((f, s, i), arms_used), eps) for i in (0, 1)]
            if set(a).isdisjoint(b):
                pairs[f+"/"+s] = [a, b]
        fs = sorted(set(p.split("/")[0] for p in pairs))
        return dict(families=fs, same=sorted(set(fs).intersection(settings["same_columns"])),
                    count=len(pairs), pairs=pairs)
    sensitivity = {str(eps): switches(PRIMITIVES, eps) for eps in settings["near_tie"]}
    main = sensitivity[str(settings["main"])]
    robust = switches(PRIMITIVES[1:], settings["main"])
    symptom_matches = [f for f in families if all(
        digest[f, "up", i, "keep"] == digest[f, "down", i, "keep"] for i in (0, 1))]
    structural = [f+"/"+s for f, s in product(families, states)
                  if good((f, s, 0), "keep") != good((f, s, 1), "keep")]
    if not all(good(c, "keep") for c in cells if c[1] == "clean"):
        raise ValueError("clean checkpoint invalid")
    result = dict(n=len(cells), trials=sum(map(len, observed.values())), failures=failed,
        first_pass="first observation per cell-arm, shared warm process and OS cache",
        unstable_outputs=[str(k) for k, d in digest.items() if len(d) != 1],
        by_arm=by_arm, comparator=comparator, oracle_ns=sum(map(oracle, cells)),
        alternatives_macro={a: statistics.mean(per_family(a).values()) for a in eligible},
        macro=savings, by_family=by_family, by_source=source_savings,
        macro_sources=statistics.mean(source_savings.values()),
        sensitivity=sensitivity, excluding_keep=robust,
        excluding_keep_and_spot=switches(PRIMITIVES[1:5], settings["main"]),
        matched_symptoms=symptom_matches, keep_correctness_switch=structural,
        checkpoint_costs={k: sum(c[k] for c in manifest["checkpoints"].values())
                          for k in ("wall_ns", "stage_ns", "verification_ns", "artifact_bytes")},
        decision=dict(switches=len(main["families"]) >= settings["min_switch"],
                      same_cols=len(main["same"]) >= settings["min_same_columns"],
                      margin=savings >= settings["min_margin"]))
    result["gate"] = all(result["decision"].values()) and not failed and not result["unstable_outputs"]
    with (folder / "cells.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["family","state","goal","best_correct","oracle_ns", *arms])
        for c in cells:
            writer.writerow([*c, "|".join(tied(best(c), settings["main"])), oracle(c),
                             *(time_for(c,a) if good(c,a) else "wrong" for a in arms)])
    return result


if __name__ == "__main__":
    path = Path(sys.argv[1])
    result = analyze(path)
    (path / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print({k:v for k,v in result.items() if k not in
           ("by_arm","sensitivity","excluding_keep","excluding_keep_and_spot")})
    print({a: (v["correct"], round(v["warm_ns"]/1e6,3)) for a,v in result["by_arm"].items()})
    print({e: [v["count"],len(v["families"]),len(v["same"])] for e,v in result["sensitivity"].items()})
