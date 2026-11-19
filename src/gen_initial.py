import os
from abc_runner import *
import time
import csv

TEST_SET = {"small": ["ex275", "ex276", "ex277", "ex278", "ex212"],
            "medium": ["ex262", "ex281", "ex282", "ex246", "ex200"],
            "large": ["ex273", "ex293", "ex252", "ex226", "ex297"]}

METHODS = {"raw": "", "bdd": "collapse", "mux": "collapse; muxes", "sopfx": "collapse; sop; fx"}

def output_path(category: str, circuit: str, label: str):
    path = os.path.join("/mnt/c/NTUlife/EDA/final/out", category, circuit)
    os.makedirs(path, exist_ok=True)
    path = os.path.join(path, f"{circuit}_{label}.aig")
    return path

def run_one(category: str, circuit: str, label: str, method: str):
    outcome = {"category": category, "circuit": circuit, "method": label}
    truth_path = f"/mnt/c/NTUlife/EDA/final/truth/{circuit}.truth"
    out_path = output_path(category, circuit, label)
    start = time.time()
    result = synthesize(truth_path, method, out_path, timeout=None)
    t = time.time() - start
    t = round(t, 1)
    if result is None:
        level = None
        area = None
        verified = None
    else:
        level, area = result
        verified = verify(truth_path, out_path, timeout=None)
    outcome["level"] = level
    outcome["area"] = area
    outcome["time"] = t
    outcome["verified"] = verified
    return outcome

def mark_pareto(results: list[dict]):
    for i in range(len(results)):
        if results[i]["level"] is None:
            results[i]["pareto"] = False
            continue
        pareto = True
        for j in range(len(results)):
            if i == j: continue
            if results[j]["level"] is None: continue
            if results[j]["level"] <= results[i]["level"] and results[j]["area"] <= results[i]["area"]:
                if results[j]["level"] == results[i]["level"] and results[j]["area"] == results[i]["area"]:
                    pareto = True
                else:
                    pareto = False
                    break
        results[i]["pareto"] = pareto

def save_csv(all_results: list[dict], path: str):
    fieldnames = all_results[0].keys()
    with open(path, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_results)

def main():
    all_results = []
    for category in TEST_SET.keys():
        for circuit in TEST_SET[category]:
            results = []
            for method in METHODS.keys():
                outcome = run_one(category, circuit, method, METHODS[method])
                results.append(outcome)
                print(outcome)
            mark_pareto(results)
            all_results += results
            save_csv(all_results, "/mnt/c/NTUlife/EDA/final/out/results.csv")

if __name__ == "__main__":
    main()
