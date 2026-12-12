#!/usr/bin/env python3
"""Experiment only (final attempt, 2026-12-12): run online.py with structure-screen AIGs added to
the inputs. online.py is not changed and the screen is not wired into it; this wrapper points
lib.roots_dir at a folder that holds the circuit's inputs plus the screen's verified AIGs.

A screen AIG is added if it passed CEC (tools/structure_screen.py keeps only those) and no input
has at most its depth and at most its ANDs; this is the rule a deployed screen could apply,
since the inputs are known when a round starts.

Usage (inside WSL, from the repository root):
  python3 area/area_v2/tools/online_structural.py --screen DIR <online.py arguments>
DIR holds DIR/aig/<bench>/*.aig as written by tools/structure_screen.py.
"""
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
V2 = os.path.dirname(HERE)
sys.path.insert(0, V2)
import library as lib  # noqa: E402


def screened(screen, bench, inputs):
    """Screen AIGs of the circuit that no input dominates, as (L, A, path)."""
    pts = [(st[0], st[1]) for st in (lib.aig_stats(f) for f in inputs) if st]
    keep = []
    for f in sorted(glob.glob(os.path.join(screen, "aig", bench, "*.aig"))):
        m = re.search(r"_L(\d+)_A(\d+)\.aig$", f)
        L, A = int(m.group(1)), int(m.group(2))
        if not any(l <= L and a <= A for l, a in pts):
            keep.append((L, A, f))
    return keep


def main():
    argv = sys.argv[1:]
    i = argv.index("--screen")
    screen = argv[i + 1]
    del argv[i:i + 2]
    bench = argv[argv.index("--bench") + 1]
    k = argv.index("--out") + 1
    argv[k] = out = os.path.abspath(argv[k])      # ABC runs in a temporary folder
    inputs = sorted(glob.glob(os.path.join(lib.roots_dir(bench), "*.aig")))
    extra = screened(screen, bench, inputs)
    roots = out.rstrip("/") + "_roots"
    os.makedirs(roots, exist_ok=True)
    for f in inputs + [p for _, _, p in extra]:
        link = os.path.join(roots, os.path.basename(f))
        if not os.path.exists(link):
            os.symlink(os.path.abspath(f), link)
    print(f"{bench}: {len(inputs)} inputs, {len(extra)} screen AIGs added: "
          + " ".join(f"{a}/{l}" for l, a, _ in extra), flush=True)
    lib.roots_dir = lambda b: roots
    import online  # noqa: E402  (uses the same library module, so it reads the folder above)
    sys.argv = [os.path.join(V2, "online.py")] + argv
    online.main()


if __name__ == "__main__":
    main()
