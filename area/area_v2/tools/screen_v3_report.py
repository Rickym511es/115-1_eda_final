#!/usr/bin/env python3
"""Tables for SCREEN_V3.md from screen_eval.py runs (evaluation.json in each run directory).

  python area/area_v2/tools/screen_v3_report.py dev=area/area_v2/data/screen_eval/dev \
      val=area/area_v2/data/screen_eval/val test=area/area_v2/data/screen_eval/test > report.md

Per run: one row per circuit and configuration, then per method (configuration "shannon+X"
against "shannon", and every configuration against "off") the circuits that improve, stay level
or get worse in screen gain, with the largest change as the representative case. All gains are
screen-level (before the Area search): dQ = Q(I u S) - Q(I) with L0, A0 from the inputs.
"""
import json
import math
from pathlib import Path
import sys

EPS = 1e-9


def load(path):
    return json.loads((Path(path) / "evaluation.json").read_text())


def by(rows):
    return {(r["bench"], r["config"]): r for r in rows}


def circuits(rows):
    return list(dict.fromkeys(r["bench"] for r in rows))


def table_circuits(name, rows):
    out = [f"### {name}: per circuit\n",
           "| circuit | set | inputs | config | L0/A0 | dQx1e3 output | dQx1e3 archive | CEC ok | added (v3) | "
           "front (v3) | min A @ L | best A at L<=L0 | screen s | compile s |",
           "|" + "---|" * 14]
    for r in rows:
        out.append(f"| {r['bench']} | {r['set']} | {r['inputs']} | {r['config']} | {r['L0']}/{r['A0']} | "
                   f"{1e3 * r['dQ_output']:.1f} | {1e3 * r['dQ_archive']:.1f} | {r['cec_ok']} | "
                   f"{r['added']} ({r['added_v3']}) | {r['front_points']} ({r['front_v3']}) | "
                   f"{r['minA']} @ {r['minA_L']} ({r['minA_source']}) | {r['bestA_at_L0']} | "
                   f"{r['screen_seconds']} | {r['compile_seconds']} |")
    return out


def compare(rows, new, ref):
    idx = by(rows)
    res = []
    for b in circuits(rows):
        if (b, new) in idx and (b, ref) in idx:
            d = idx[(b, new)]["dQ_output"] - idx[(b, ref)]["dQ_output"]
            a = 100 * (1 - idx[(b, new)]["minA"] / idx[(b, ref)]["minA"])
            res.append((b, d, a))
    return res


def table_methods(name, rows):
    configs = list(dict.fromkeys(r["config"] for r in rows))
    out = [f"\n### {name}: configurations against the original screen (off) and against recursive Shannon\n",
           "| config | vs | circuits | better | same | worse | net dQx1e3 | weighted AND reduction | "
           "min-AND reduction | representative case |", "|" + "---|" * 10]
    for c in configs:
        for ref in ("off", "shannon"):
            if c == ref or (ref == "shannon" and not c.startswith("shannon+")):
                continue
            res = compare(rows, c, ref)
            if not res:
                continue
            better = [x for x in res if x[1] > EPS]
            worse = [x for x in res if x[1] < -EPS]
            net = sum(x[1] for x in res)
            wred = sum(100 * (1 - math.exp(-x[1])) for x in res) / len(res)
            ared = sum(x[2] for x in res) / len(res)
            rep = max(res, key=lambda x: abs(x[1]))
            case = f"{rep[0]} {1e3 * rep[1]:+.1f}" if abs(rep[1]) > EPS else "-"
            out.append(f"| {c} | {ref} | {len(res)} | {len(better)} | {len(res) - len(better) - len(worse)} | "
                       f"{len(worse)} | {1e3 * net:+.1f} | {wred:+.2f}% | {ared:+.2f}% | {case} |")
    return out


def table_attribution(name, rows):
    acc = {}
    for r in rows:
        if r["config"] == "off":
            continue
        for m, d in r["per_method"].items():
            a = acc.setdefault((r["config"], m), {"circuits": 0, "emitted": 0, "cec_ok": 0, "added": 0, "front": 0})
            a["circuits"] += 1
            for k in ("emitted", "cec_ok", "added", "front"):
                a[k] += d[k]
        for m, st in r["stats"].items():
            a = acc.setdefault((r["config"], "stats:" + m), {"circuits": 0, "hit": 0, "built": 0})
            a["circuits"] += 1
            a["hit"] = a.get("hit", 0) + st.get("hit", 0)
            a["built"] = a.get("built", 0) + st.get("built", 0)
    out = [f"\n### {name}: method attribution (sums over circuits)\n",
           "| config | method | hits | built | emitted | CEC ok versions | added | front points |",
           "|" + "---|" * 8]
    for (c, m), a in sorted(acc.items()):
        if m.startswith("stats:"):
            continue
        st = acc.get((c, "stats:" + m.replace("used:", "")), {})
        if not m.startswith("used:"):
            st = {}
        out.append(f"| {c} | {m} | {st.get('hit', '')} | {st.get('built', '')} | {a['emitted']} | {a['cec_ok']} | "
                   f"{a['added']} | {a['front']} |")
    return out


def main():
    lines = []
    for arg in sys.argv[1:]:
        name, path = arg.split("=", 1)
        rows = load(path)
        lines += table_circuits(name, rows) + table_methods(name, rows) + table_attribution(name, rows) + [""]
    print("\n".join(lines))


if __name__ == "__main__":
    main()
