import os
from abc_runner import *
import time
import csv
import shutil

BASE_DIR = "/mnt/c/NTUlife/EDA/final"
OUT_DIR = os.path.join(BASE_DIR, "out")
TRUTH_DIR = os.path.join(BASE_DIR, "truth")

TEST_SET = {"small": ["ex275", "ex276", "ex277", "ex278", "ex212"],
            "medium": ["ex262", "ex281", "ex282", "ex246", "ex200"],
            "large": ["ex273", "ex293", "ex252", "ex226", "ex297"]}

METHODS = {"raw": "", "bdd": "collapse", "mux": "collapse; muxes", "sopfx": "collapse; sop; fx", "rev": "collapse -o; muxes",
           "sopfx_nr": "collapse -r; sop; fx", "dsd": "collapse; dsd"}

POST = {"none": "", "bal": "balance", "rs2": "resyn2", "dc2": "dc2", "gdc2": "&get; &dc2; &put",
        "c2rs": "compress2rs", "ifg": "if -g", "sopb": "&get; &sopb; &put", "dsdb": "&get; &dsdb; &put", "rs2ifg": "resyn2; if -g",
        "dc2bal": "dc2; balance", "c2rsbal": "compress2rs; balance", "synch": "&get; &synch2; &put", "b": "&get; &b; &put", "map6": "&get; &dch; &if -K 6; &mfs; &st; &put",
        "rs2x3": "resyn2; resyn2; resyn2", "c2rsx2": "compress2rs; compress2rs"}

# Stage 2 / Stage 3 skip "none": applying an empty script only copies the start AIG
POST_LABELS = [label for label in POST.keys() if label != "none"]

FIELDNAMES = ["category", "circuit", "stage", "construction", "post", "level", "area", "time", "verified", "pareto", "path"]


def circuit_dir(category: str, circuit: str):
    path = os.path.join(OUT_DIR, category, circuit)
    os.makedirs(path, exist_ok=True)
    return path


def output_path(category: str, circuit: str, label: str):
    return os.path.join(circuit_dir(category, circuit), f"{circuit}_{label}.aig")


def run_one(category: str, circuit: str, stage: int, construction: str, post: str,
            script: str, out_path: str, source: str = None):
    """
    source is None      -> start from the truth table (synthesize)
    source is .aig path -> start from that AIG (optimize)
    Verification always compares against the original truth table.
    """
    truth_path = os.path.join(TRUTH_DIR, f"{circuit}.truth")
    start = time.time()
    if source is None:
        result = synthesize(truth_path, script, out_path, timeout=None)
    else:
        result = optimize(source, script, out_path, timeout=None)
    t = round(time.time() - start, 1)

    if result is None:
        level, area, verified = None, None, None
    else:
        level, area = result
        verified = verify(truth_path, out_path, timeout=None)

    outcome = {"category": category, "circuit": circuit, "stage": stage,
               "construction": construction, "post": post,
               "level": level, "area": area, "time": t,
               "verified": verified, "pareto": False, "path": out_path}
    print(f"[{category}] {circuit} stage{stage} {construction}/{post}: ({level}, {area}) {t}s verified={verified}")
    return outcome


def mark_pareto(results: list[dict]):
    for i in range(len(results)):
        # failed or unverified results never count as Pareto points
        if results[i]["level"] is None or results[i]["verified"] is not True:
            results[i]["pareto"] = False
            continue
        pareto = True
        for j in range(len(results)):
            if i == j: continue
            if results[j]["level"] is None or results[j]["verified"] is not True: continue
            if results[j]["level"] <= results[i]["level"] and results[j]["area"] <= results[i]["area"]:
                if results[j]["level"] == results[i]["level"] and results[j]["area"] == results[i]["area"]:
                    pareto = True
                else:
                    pareto = False
                    break
        results[i]["pareto"] = pareto


def unique_pareto(results: list[dict]):
    """Pareto results with duplicate (level, area) removed, sorted by level."""
    seen = set()
    picked = []
    for r in sorted(results, key=lambda r: (r["level"] or 0, r["area"] or 0)):
        if not r["pareto"]: continue
        key = (r["level"], r["area"])
        if key in seen: continue
        seen.add(key)
        picked.append(r)
    return picked


def export_pareto(results: list[dict], cdir: str, circuit: str):
    """Copy each Pareto point to pareto/ as ex2NN_LLL.aig (contest naming)."""
    pdir = os.path.join(cdir, "pareto")
    os.makedirs(pdir, exist_ok=True)
    for r in unique_pareto(results):
        dst = os.path.join(pdir, f"{circuit}_{r['level']:03d}.aig")
        shutil.copy(r["path"], dst)


def save_csv(all_results: list[dict], path: str):
    with open(path, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(all_results)


def process_circuit(category: str, circuit: str):
    results = []

    # Stage 1: construction methods, from the truth table
    for c_label, c_script in METHODS.items():
        out_path = output_path(category, circuit, c_label)
        results.append(run_one(category, circuit, 1, c_label, "", c_script, out_path))

    # Stage 2: every successful Stage 1 AIG x every POST script
    stage1 = [r for r in results if r["verified"] is True]
    for s in stage1:
        for p_label in POST_LABELS:
            out_path = output_path(category, circuit, f"{s['construction']}__{p_label}")
            results.append(run_one(category, circuit, 2, s["construction"], p_label,
                                   POST[p_label], out_path, source=s["path"]))

    # Stage 3: current Pareto points x every POST script
    mark_pareto(results)
    starts = unique_pareto(results)
    for i, s in enumerate(starts):
        for p_label in POST_LABELS:
            out_path = output_path(category, circuit, f"r2_{i}__{p_label}")
            results.append(run_one(category, circuit, 3, f"r2_{i}", p_label,
                                   POST[p_label], out_path, source=s["path"]))

    mark_pareto(results)
    export_pareto(results, circuit_dir(category, circuit), circuit)

    points = [(r["level"], r["area"]) for r in unique_pareto(results)]
    print(f"[{category}] {circuit} done: {len(points)} Pareto points {points}")
    return results


def main():
    all_results = []
    for category in TEST_SET.keys():
        for circuit in TEST_SET[category]:
            all_results += process_circuit(category, circuit)
            save_csv(all_results, os.path.join(OUT_DIR, "results.csv"))


if __name__ == "__main__":
    main()
