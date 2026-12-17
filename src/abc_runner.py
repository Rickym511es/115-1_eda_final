import subprocess
import re
import os

# Repository root = the folder above src/ (works on any computer, from any working directory)
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ABC executable: set the environment variable ABC_BIN to use another location,
# e.g.  export ABC_BIN=~/iwls/abc/abc   (default: <repo>/abc/abc)
ABC_BIN = os.path.expanduser(os.environ.get("ABC_BIN", os.path.join(REPO_DIR, "abc", "abc")))
# abc.rc (defines resyn2, compress2rs, ...) sits next to the ABC executable
ABC_RC = os.path.join(os.path.dirname(ABC_BIN), "abc.rc")

def run_abc(script: str, timeout: int = 60):
    try:
        script = "source " + ABC_RC + "; " + script
        result = subprocess.run([ABC_BIN, "-c", script], capture_output=True, text=True, timeout=timeout)
        return result.stdout + result.stderr
    except subprocess.TimeoutExpired:
        return None

def parse_stats(text: str):
    if text is None:
        return None
    area = re.findall(r"and\s*=\s*(\d+)", text)
    level = re.findall(r"lev\s*=\s*(\d+)", text)
    if len(area) == 0 or len(level) == 0:
        return None
    return (int(level[-1]), int(area[-1]))

def synthesize(truth_path: str, method: str, outpath: str, timeout: int = 60):
    method = method + "; strash"
    script = "read_truth -xf " + truth_path + "; strash; " + method + "; print_stats; write_aiger " + outpath
    result = run_abc(script, timeout)
    return parse_stats(result)

def verify(truth_path: str, aig_path: str, timeout: int = 120):
    script = "read_truth -xf " + truth_path + "; st; &get; &cec -t " + aig_path
    result = run_abc(script, timeout)
    if result is None: return False
    result = result.lower()
    N = result.find("not equivalent")
    if N != -1: return False
    N = result.find("equivalent")
    if N != -1: return True
    return False

def optimize(in_path: str, script: str, out_path: str, timeout:int = 60):
    s = "read_aiger " + in_path + "; strash; " + script + "; strash; print_stats; write_aiger " + out_path
    result = run_abc(s, timeout)
    return parse_stats(result)

if __name__ == "__main__":
    num = 200
    method = "balance"
    name = {"": "raw", "balance": "bal", "resyn2": "rs2", "resyn2; balance": "rs2bal"}
    TRUTH_PATH = os.path.join(REPO_DIR, "benchmarks", "truth", f"ex{num}.truth")
    OUT_PATH = os.path.join(REPO_DIR, "out", f"ex{num}_{name[method]}.aig")
    print(synthesize(TRUTH_PATH, method, OUT_PATH))
    print(verify(TRUTH_PATH, OUT_PATH))