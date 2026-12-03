# Area optimization

This folder holds the area part of the project: given the AIGs the teammates produce for a
benchmark (a delay/area curve), make them smaller (fewer AND nodes) without changing their
function. Only ABC and its built-in commands are used; the scripts decide which commands
to run, on which AIG, for how long, and which results to keep.

Only the current strategy is kept here. The earlier versions (single-AIG strategies, the
operator benchmark, curve versions 1-3, the structure experiments), their results and why
they were replaced are written up in [HISTORY.md](HISTORY.md) (in Chinese).

## Layout

```
area/
  README.md          this file
  HISTORY.md         development history: earlier versions, results, why they were replaced
  common.py          shared helpers: run ABC, read sizes, check equivalence, write CSV
  curve.py           the strategy: improve a whole delay/area curve (version 4)
  tools/
    make_curve.py    a stand-in input curve for one benchmark (until the teammates' AIGs arrive)
    plot_curve.py    charts of one curve.py run
  charts/
    ex204_curve.png      current result on ex204: input, result and best-known curves
    ex204_progress.png   the same run over time: actions, time and savings per action kind
    history/             the figures of HISTORY.md
  docs/              PDFs for our own reading (not in git)
  data/              everything the scripts generate (not in git)
    curves/<bench>/input/   the input curve
    curves/<bench>/run*/    curve.py results: front/, nodes.csv, actions.csv, charts
```

## The strategy (`curve.py`)

- **Press.** Every point of the curve is pressed down with the level-preserving SAT-based
  commands `&rrr2`, `&rrr2 -Y 1`, `&rrr2 -X 2` and `&eslim3` (`&transduction -l` as well
  on AIGs of at most 500 ANDs). These were the only commands that kept saving area in the
  operator benchmark.
- **Tangent rule with a relaxed rate.** Moving a point to the right (more levels, fewer
  ANDs) is judged against the tangent of the curve at its smallest point. The exchange
  rate is capped at `--kappa` ANDs per level (default 4), the measured price at which the
  depth teammate can pull a point back with `&sopb`.
- **Trial points instead of rejection.** A result above the tangent is kept as a trial
  point and tried again with probability `P(g > d)`.
- **Thompson sampling.** Each step draws a gain for every candidate action from a Gaussian
  gain model (prior from measurements, shrinkage weight 2, decay 0.5 per repeat) and runs
  the best gain per second.
- **Ladder.** `--ladder-workers` (default 2 of 8) are reserved for extensions under depth
  caps of +25 %, +50 %, +100 % and no cap.
- **Output.** The Pareto front of every AIG met, so the depth teammate also gets the small
  deep ones.

The full model with its parameters is in the docstring of `curve.py` and in
`docs/curve_strategy.pdf`.

## Current result (ex204, 40 min, 8 workers; ANDs/levels)

| | points |
|---|---|
| input (16 AIGs, 7 build methods) | 4011/14, 3977/15, 1851/16, 1745/22, 1666/23 |
| **result** | 2666/14, **1280/15**, 1196/19, 1191/20, 1169/24, 1157/26, 1126/27, 1122/40, 1116/71 |
| best known (contest) | 1233/14, 1192/15, 904/16, 810/17, 772/19, 764/20, 636/24, 612/27, 587/29 |

Every result point passed `cec` against the truth table. At 15 levels the result is 1.07x
the best known; the smallest area stays near 1100 while the best known reaches 587/29.
HISTORY.md, sections 3 to 5, explains why this gap is structural.

## Running

ABC runs inside WSL (Ubuntu); run the Python scripts there, from the repository root:

```bash
python3 area/tools/make_curve.py --from-truth ex204
python3 area/curve.py area/data/curves/ex204/input --budget 2400 -j 8 --out area/data/curves/ex204/run_v4
```

The chart script needs matplotlib, which is installed for the Windows Python only:

```bash
python area/tools/plot_curve.py area/data/curves/ex204/run_v4
```

Every result is checked against the benchmark's truth table with
`read_truth -xf exNNN.truth; cec -n file.aig`, and the outcome is written to `nodes.csv`.
