"""
Live demo of the methods: run each optimization step once with ABC (a few seconds each),
print the before / after numbers in the terminal, then write a slide page that shows the
two AIGs of every step side by side with the critical path marked.

  python3 src/demo_methods.py                  # ex265, the 4-bit divider
  python3 src/demo_methods.py --case ex265 --out demo/methods_ex265

The steps copy what the modules do (gen_initial, delay, area) with fixed seeds and
iteration limits instead of time limits, so every run with the same ABC gives the same
numbers. The seeds are chosen for the project's ABC (ff1075f9); another ABC build can
give other numbers.
Output: <out>/sNN.aig (the AIG after every step) and <out>/index.html (open in a browser;
right / left arrow = next / previous slide). Running it again overwrites <out>.
"""
import argparse
import json
import os
import re
import subprocess
import time

from abc_runner import REPO_DIR, ABC_BIN, ABC_RC
from demo_anim import layout
import pipeline

TRUTH_DIR = os.path.join(REPO_DIR, "benchmarks", "truth")

ABOUT = {"ex265": "4 位元除法器：a = x0～x3、b = x4～x7，輸出 y = a ÷ b（整數除法）"}

# (id, section, title, from-step, ABC commands, explanation lines)
# {T} = truth table, {Q}/{INV} = permutation files of the best variable order
STEPS = [
    ("raw", "初始電路", "Truth table 直接轉成 AIG", None,
     "read_truth -xf {T}; strash",
     ["每個輸出的 truth table 直接展開成 AND / NOT，完全沒有共用",
      "這是所有方法的起點"]),
    ("bdd", "初始電路", "用 BDD 建構（原始的 variable order）", None,
     "read_truth -xf {T}; strash; collapse; muxes; strash",
     ["collapse 先建 BDD，muxes 再把每個 BDD 節點換成一個 MUX",
      "BDD 會讓相同的子函數只出現一次，所以比直接展開小"]),
    ("order", "初始電路", "換 variable order 再建 BDD", None,
     "read_truth -xf {T}; strash; permute -o -f -I {Q}; collapse; muxes; strash; "
     "permute -o -f -I {INV}; strash",
     ["BDD 的大小取決於輸入的排列順序",
      "gen_initial 會試很多種順序（這裡試 {N_ORDERS} 種），留下最好的：{ORDER_NAME}",
      "建好之後再把輸入換回原本的順序，電路的功能不變"]),
    ("script", "初始電路", "ABC 最佳化腳本（compress2rs）", "order",
     "compress2rs",
     ["gen_initial 的第二階段：對每個起點套用 16 種 ABC 腳本",
      "compress2rs = 一連串 balance、rewrite、refactor、resub，面積和層數一起壓",
      "這一步的結果就是 gen_initial 交給後面模組的起點"]),
    ("ifg", "壓 delay", "以 delay 為目標重新 mapping（&dch; &if -g）", "script",
     "&get; &dch; &if -g; &put",
     ["&dch 先記下多種等價的結構（choices），&if -g 再挑層數最少的組合方式",
      "層數變少，但面積變大：用 area 換 delay",
      "delay 模組的每一步都限制面積最多只能增加 10%"]),
    ("dsifg", "壓 delay", "先縮面積、再壓層數（&deepsyn → &if -g）", "script",
     "&get; &deepsyn -J 200 -S 3; &dch; &if -g; &put",
     ["delay 模組的 extra move「x_ds_ifg」",
      "&deepsyn 先把電路縮小（隨機搜尋，固定 seed），&if -g 再把層數壓下來",
      "和上一頁從同一個起點出發，結果兩邊都比較好：先縮小，壓 delay 的空間更大"]),
    ("rrr", "壓 area", "固定層數縮面積（&rrr2）", "dsifg",
     "&get; &rrr2; &put",
     ["area 模組的主要工具：用 SAT 找出多餘的連線，再用其他節點替代（resubstitution）",
      "預設不允許層數增加，所以 delay 不變、面積變小"]),
    ("ladder", "壓 area", "允許層數增加，換更小的面積（&rrr2 -M 15）", "rrr",
     "&get; &rrr2 -M 15 -Y 1 -R 2; &put",
     ["-M 15：允許層數最多增加 15%；-Y 1：反覆執行直到沒有改善",
      "可以跳出「層數不能變」造成的局部最佳：多花一點 delay，面積可以再小很多",
      "area 模組的 ladder 就是這個想法；不同的取捨各成一個 Pareto 點，所以要交一整條曲線"]),
]


def run(script, timeout=300):
    res = subprocess.run([ABC_BIN, "-c", f"source {ABC_RC}; {script}"],
                         capture_output=True, text=True, timeout=timeout)
    out = res.stdout + res.stderr
    if "unknown command" in out or "Error" in out:
        raise SystemExit(f"ABC failed:\n  {script}\n{out[-800:]}")
    return out


def stats(path):
    m = re.findall(r"and\s*=\s*(\d+)\s+lev\s*=\s*(\d+)", run(f"read {path}; print_stats"))
    return int(m[-1][1]), int(m[-1][0])            # (level, area)


def write_perm(order, folder, name):
    q = [x + 1 for x in order]
    inv = [0] * len(q)
    for i, x in enumerate(q):
        inv[x - 1] = i + 1
    paths = []
    for suffix, vals in (("q", q), ("inv", inv)):
        p = os.path.join(folder, f"{name}.{suffix}")
        with open(p, "w") as fh:
            fh.write(" ".join(map(str, vals)))
        paths.append(p)
    return paths


def orders(n):
    h = n // 2
    inter = [x for pair in zip(range(h), range(h, 2 * h)) for x in pair] + list(range(2 * h, n))
    return {"原始順序": list(range(n)), "反向": list(range(n))[::-1],
            "交錯（a0 b0 a1 b1 …）": inter, "交錯反向": inter[::-1]}


def critical_path(lay):
    """Edges of one longest input -> output path (a list of [src, dst])."""
    node = {n["id"]: n for n in lay["nodes"]}
    fanin = {}
    for s, t, _ in lay["edges"]:
        fanin.setdefault(t, []).append(s)
    col = {n["id"]: n["col"] for n in lay["nodes"]}
    outs = [n["id"] for n in lay["nodes"] if n["kind"] == "po"]
    start = max(outs, key=lambda o: col[fanin[o][0]])
    path, cur = [], start
    while fanin.get(cur):
        prev = max(fanin[cur], key=lambda f: col[f])
        path.append([prev, cur])
        cur = prev
        if node[cur]["kind"] != "and":
            break
    return path


def main():
    p = argparse.ArgumentParser(description="Run each optimization method once and show it.")
    p.add_argument("--case", default="ex265")
    p.add_argument("--out", help="output folder (default demo/methods_<case>)")
    args = p.parse_args()

    truth = os.path.join(TRUTH_DIR, f"{args.case}.truth")
    out = os.path.join(REPO_DIR, args.out or os.path.join("demo", f"methods_{args.case}"))
    os.makedirs(out, exist_ok=True)
    n_in = int(round(len(open(truth).readline().strip()).bit_length() - 1))

    # best variable order for the BDD (tried live, a fraction of a second each)
    print(f"\n{args.case}: {ABOUT.get(args.case, f'{n_in} inputs')}\n")
    best, tried = None, []
    for k, (name, order) in enumerate(orders(n_in).items()):
        q, inv = write_perm(order, out, f"order{k}")
        tmp = os.path.join(out, "order_try.aig")
        run(f"read_truth -xf {truth}; strash; permute -o -f -I {q}; collapse; muxes; strash; "
            f"permute -o -f -I {inv}; strash; write_aiger {tmp}")
        lvl, area = stats(tmp)
        print(f"   variable order {name:<16} -> {area:>4} ANDs, {lvl:>2} levels")
        tried.append([name, lvl, area])
        if best is None or (area, lvl) < (best[2], best[1]):
            best = (name, lvl, area, q, inv)
    os.remove(tmp)

    slides, files = [], {}
    for k, (sid, section, title, src, cmd, lines) in enumerate(STEPS, 1):
        cmd = cmd.format(T=truth, Q=best[3], INV=best[4])
        dst = os.path.join(out, f"s{k:02d}_{sid}.aig")
        script = (f"read {files[src]}; " if src else "") + f"{cmd}; strash; write_aiger {dst}"
        t0 = time.time()
        run(script)
        secs = time.time() - t0
        files[sid] = dst
        lvl, area = stats(dst)
        before = stats(files[src]) if src else None
        lines = [l.format(N_ORDERS=len(orders(n_in)), ORDER_NAME=best[0]) for l in lines]
        shown_cmd = cmd.replace(truth, f"{args.case}.truth")
        shown_cmd = shown_cmd.replace(best[3], "best.q").replace(best[4], "best.inv")
        arrow = f"({before[0]}, {before[1]}) -> " if before else ""
        print(f"[{k}/{len(STEPS)}] {section} | {title}\n      {shown_cmd}\n"
              f"      {arrow}({lvl} levels, {area} ANDs)   {secs:.1f} s")
        slides.append({"id": sid, "section": section, "title": title, "cmd": shown_cmd,
                       "lines": lines, "secs": round(secs, 1), "from": src,
                       "graph": layout(dst)})

    # the BDD slides compare with the step before them, not with nothing
    prev_of = {"bdd": "raw", "order": "bdd"}
    by_id = {s["id"]: s for s in slides}
    for s in slides:
        s["from"] = s["from"] or prev_of.get(s["id"])
        s["graph"]["crit"] = critical_path(s["graph"])

    final = files[STEPS[-1][0]]
    cec = run(f"read_truth -xf {truth}; strash; cec -n {final}")
    ok = "Networks are equivalent" in cec
    print(f"\ncec -n against the truth table: {'equivalent' if ok else 'NOT EQUIVALENT'}")

    vbs = pipeline.load_vbs(args.case)
    pts = [[s["graph"]["levels"], s["graph"]["ands"]] for s in slides]
    data = {"case": args.case, "about": ABOUT.get(args.case, ""), "slides": slides,
            "vbs": sorted([[l, a] for l, a in vbs.items()]), "cec": ok,
            "orders": tried, "best_order": best[0], "points": pts}
    template = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "demo_methods_template.html"), encoding="utf-8").read()
    page = os.path.join(out, "index.html")
    with open(page, "w", encoding="utf-8") as fh:
        fh.write(template.replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":"))))
    print(f"open in a browser: {os.path.relpath(page, REPO_DIR)}")


if __name__ == "__main__":
    main()
