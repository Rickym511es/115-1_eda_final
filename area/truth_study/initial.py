"""Generate verified initial AIGs without running the study or constructing the MUX baseline."""
from pathlib import Path

from . import models
from .logic import AIG, verify

HERE = Path(__file__).resolve().parent
TABLES = HERE.parents[1] / "benchmarks" / "truth"
CASES = (200, 212, 226, 246, 252, 262, 273, 275, 276, 277, 278, 281, 282, 293, 297)


def read(case, truth=None):
    path = Path(truth) if truth is not None else TABLES / f"ex{case}.truth"
    lines = path.read_bytes().split()
    if not lines:
        raise ValueError(f"empty truth table: {path}")
    size = len(lines[0])
    if size & (size-1) or any(len(s) != size or not set(s) <= {48, 49} for s in lines):
        raise ValueError(f"invalid binary truth table: {path}")
    words = [sum((c-48) << j for j, c in enumerate(row)) for row in zip(*lines)][::-1]
    return size.bit_length()-1, lines, words


def candidates(case, words):
    if 275 <= case <= 278:
        yield "delta", lambda g: models.sqrt_delta(g, 1)
        yield "threshold", lambda g: models.sqrt_threshold(g, g.x)
    elif case in (281, 282):
        yield "prefix", lambda g: models.prefix_switch(g, g.n)
        yield "block3", lambda g: models.prefix_switch(g, 3)
    elif case == 297:
        yield "even_orbits", lambda g: models.ex297(g, words)
    else:
        yield "model", getattr(models, f"ex{case}")


BENCHES = tuple(f"ex{i}" for i in CASES)
CACHE = HERE / "aig"


def initial_aigs(bench, truth, cached=False):
    """Yield (variant, bytes, ANDs, levels) only after exhaustive binary simulation."""
    if bench not in BENCHES:
        raise ValueError(f"no case-specific model for {bench}")
    case = int(bench[2:])
    n, lines, words = read(case, truth)
    for name, build in candidates(case, words):
        if cached:
            data = (CACHE / f"{bench}_{name}.aig").read_bytes()
        else:
            g = AIG(n)
            data = g.binary(build(g))
        area, depth = verify(data, lines)
        yield name, data, area, depth
