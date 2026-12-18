"""Run a teammate script unchanged, but with the "fork" multiprocessing start method.

Python 3.14 defaults to "forkserver", which fails on WSL1 (EOFError in the pool); the scripts
themselves are not edited.  The script becomes sys.modules["__main__"], so pool tasks that
refer to its functions still pickle.  Usage: python3 run_fork.py script.py [args...]
"""
import multiprocessing
import os
import sys
import types

multiprocessing.set_start_method("fork")
script = os.path.abspath(sys.argv[1])
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(script))
main = types.ModuleType("__main__")
main.__file__ = script
sys.modules["__main__"] = main
exec(compile(open(script, encoding="utf-8").read(), script, "exec"), main.__dict__)
