#!/usr/bin/env python3
"""A/L changes of the AIG front per screen configuration (screen_eval.py runs of one directory).

For every circuit: the inputs I, the front after the original screen (I u S_off), and for each
configuration the AIGs that enter the front beyond I u S_off, written as A/L with the best area
the front had at that depth before. A point counts only if it has strictly fewer ANDs than every
earlier point at the same or a smaller depth. dQ is Q(I u S_off u S_c) - Q(I u S_off) with L0, A0
from I (lib.quality), the same rule as screen_eval.py.

  python area/area_v2/tools/screen_v3_changes.py area/area_v2/data/screen_eval/test > changes.md
"""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import library as lib  # noqa: E402
from screen_eval import admitted, pareto, versions  # noqa: E402

ORDER = ["base", "shannon", "shannon+unate", "shannon+davio", "shannon+dsd", "shannon+acd",
         "shannon+legacy_sub", "shannon+ofd", "shannon+symmetry", "shannon+near",
         "shannon+unate+davio+dsd+acd+legacy_sub", "all"]
SHORT = {"shannon+unate+davio+dsd+acd+legacy_sub": "selected", "all": "all"}


def short(c):
    return SHORT.get(c, c.replace("shannon+", "+"))


def best_at(points, L):
    a = [p[1] for p in points if p[0] <= L]
    return min(a) if a else None


def improvements(before, added):
    """Points of `added` that lower the staircase of `before`, with the old value there."""
    out = []
    front = pareto(before + added)
    for p in front:
        if p[4] in ("input",) or p in before:
            continue
        prev = best_at(before, p[0])
        if prev is None or p[1] < prev:
            out.append((p[0], p[1], prev, p[4], p[6]))
    return out


def fmt(changes):
    return "; ".join(f"{a}/{l}（原 {prev}）" + ("" if kind.startswith("v3_") else f" {kind}")
                     for l, a, prev, kind, _ in changes) or "—"


def main():
    store = Path(sys.argv[1])
    benches = list(dict.fromkeys(p.name.split("__")[0] for p in sorted((store / "runs").glob("*__off.json"))))
    order = json.loads((store / "run.json").read_text())["bench"] if (store / "run.json").exists() else benches
    benches = [b for b in order if b in benches]
    configs = [c for c in ORDER if any((store / "runs" / f"{b}__{c}.json").exists() for b in benches)]
    rows = {}
    detail = []
    for b in benches:
        inp = json.loads((store / "inputs" / f"{b}.json").read_text())
        I = [(int(r["L"]), int(r["A"]), r["path"], r["hash"], "input", "", "") for r in inp["inputs"] if r["cec"] == "ok"]
        L0 = min(p[0] for p in I)
        A0 = min(p[1] for p in I if p[0] == L0)
        off = versions(json.loads((store / "runs" / f"{b}__off.json").read_text()))
        S_off = admitted(I, off)
        base = I + S_off
        q_base = lib.quality([p[:2] for p in base], L0, A0)
        q_in = lib.quality([p[:2] for p in I], L0, A0)
        fin = pareto(I)
        minI = min(I, key=lambda p: (p[1], p[0]))
        minB = min(base, key=lambda p: (p[1], p[0]))
        detail.append(f"\n#### {b}（L0/A0 = {L0}/{A0}）\n")
        detail.append(f"- 原始輸入 front（A/L）：{', '.join(f'{p[1]}/{p[0]}' for p in fin)}")
        detail.append(f"- 原版 screen 加入 front：{fmt(improvements(I, S_off))}；ΔQ×1e3 {1e3 * (q_base - q_in):.1f}；"
                      f"最小 A {minI[1]}/{minI[0]} → {minB[1]}/{minB[0]}")
        groups = {}
        smallest = {}
        for c in configs:
            path = store / "runs" / f"{b}__{c}.json"
            if not path.exists():
                continue
            v3 = [v for v in versions(json.loads(path.read_text())) if v[4].startswith("v3_")]
            S = admitted(I, off + v3)
            new = [s for s in S if s[4].startswith("v3_")]
            ch = improvements(base, new)
            q = lib.quality([p[:2] for p in I + S], L0, A0)
            allp = I + S
            m = min(allp, key=lambda p: (p[1], p[0]))
            rows[(b, c)] = {"dq": q - q_base, "changes": ch, "minA": m[1], "minL": m[0], "minB": minB,
                            "added": len(new), "best_new": min(new, key=lambda p: (p[1], p[0])) if new else None}
            key = (fmt(ch), round(1e3 * (q - q_base), 1))
            groups.setdefault(key, []).append(short(c))
            if v3:
                s = min(v3, key=lambda p: (p[1], p[0]))
                smallest.setdefault(f"{s[1]}/{s[0]}", []).append(short(c))
        for (text, dq), cs in groups.items():
            if text == "—":
                detail.append(f"- {', '.join(cs)}：沒有新的 front 點")
            else:
                detail.append(f"- {', '.join(cs)}：{text}；淨 ΔQ×1e3 {dq:+.1f}")
        detail.append("- v3 最小 AIG（A/L，含被支配者）：" + "；".join(f"{v} {', '.join(cs)}" for v, cs in smallest.items()))

    out = ["## 各方法在 15 題的篩選收益（相對「原始輸入＋原版 screen」）\n",
           "| 設定 | 有改善的題數 | 淨 ΔQ×1e3 合計 | 新 front 點數 | 最小 A 下降的題 |", "|---|---|---|---|---|"]
    for c in configs:
        rs = [(b, rows[(b, c)]) for b in benches if (b, c) in rows]
        better = sum(r["dq"] > 1e-9 for _, r in rs)
        npts = sum(len(r["changes"]) for _, r in rs)
        mins = [f"{b} {r['minB'][1]}/{r['minB'][0]} → {r['minA']}/{r['minL']}" for b, r in rs if r["minA"] < r["minB"][1]]
        out.append(f"| {short(c)} | {better}/{len(rs)} | {1e3 * sum(r['dq'] for _, r in rs):+.1f} | {npts} | "
                   f"{'; '.join(mins) or '—'} |")
    out += ["\n## 每題淨 ΔQ×1e3（空白 = 0）\n",
            "| 電路 | " + " | ".join(short(c) for c in configs) + " |", "|---|" + "---|" * len(configs)]
    for b in benches:
        cells = []
        for c in configs:
            r = rows.get((b, c))
            cells.append("" if r is None or abs(r["dq"]) < 5e-5 else f"{1e3 * r['dq']:+.1f}")
        out.append(f"| {b} | " + " | ".join(cells) + " |")
    out += ["\n## 每題 front 的 A/L 變化\n",
            "格式為 `A/L（原 A）`：新 AIG 的 AND 數／層數，括號內是加入前同深度（含更淺）的最佳 AND 數。"
            "設定名稱中 `+X` 代表 `shannon+X`，selected = `shannon,unate,davio,dsd,acd,legacy_sub`。"]
    print("\n".join(out + detail))


if __name__ == "__main__":
    main()
