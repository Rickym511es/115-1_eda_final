# Copy of area/data/final_r1/launch.sh as it was run (<repo> = repository root in WSL).
#!/bin/bash
# One area round of the final module on the 15 test circuits: main 75d5758 (= area babb57d),
# README command: knn k=5, --memory, --overhead 0, --root-quota 0.4 --root-smallest,
# --keep-shallower, default --deadline 3600, --workers 2, inputs = area/truth_study/starts/<bench>.
# (A first try without --keep-shallower, stopped after 10 minutes, is in ../final_r1_asis_aborted.)
#
# The scheduler comparison (area/data/compare, run_compare.py) stays frozen with SIGSTOP while this
# runs: its finished online.py runs wait as zombies, so their exit codes are kept. Benches start as
# slots free up, at most SLOTS live online.py runs on the machine at once. When every bench here
# has ended, run_compare gets SIGCONT, records its finished runs and goes on.
#
# Start (inside WSL, repository root):
#   setsid nohup bash area/data/final_r1/launch.sh > area/data/final_r1/launch.log 2>&1 < /dev/null &
cd <repo> || exit 1
OUT=area/data/final_r1
SLOTS=8
COMPARE=$(pgrep -f "area/tools/run_compare.py run" | head -1)
BENCHES="ex226 ex297 ex200 ex273 ex278 ex277 ex293 ex262 ex246 ex252 ex212 ex281 ex282 ex275 ex276"

stamp() { date '+%H:%M:%S'; }
running() {  # live (non-zombie) online.py processes, from any experiment
  ps -eo stat,args | awk '$1 !~ /^Z/ && /area\/online.py/ && !/awk/' | wc -l
}

if [ -n "$COMPARE" ]; then
  kill -STOP "$COMPARE" && echo "$(stamp) run_compare.py pid $COMPARE frozen"
fi
git rev-parse HEAD > $OUT/commit.txt
git diff --quiet HEAD -- area/online.py area/library.py area/structural_inputs.py area/pool area/truth_study \
  && echo "$(stamp) module files clean at $(cat $OUT/commit.txt)" || echo "$(stamp) WARNING: module files differ from HEAD"

pids=()
for b in $BENCHES; do
  while [ "$(running)" -ge "$SLOTS" ]; do sleep 20; done
  mkdir -p $OUT/$b
  python3 area/online.py --bench $b --input-dir area/truth_study/starts/$b --out $OUT/$b/run \
    --scheduler knn --k 5 --memory --overhead 0 --root-quota 0.4 --root-smallest --keep-shallower \
    > $OUT/$b/online.log 2>&1 &
  pids+=($!)
  echo "$(stamp) start $b (pid $!, $(running) online.py running)"
  echo "$!" > $OUT/$b/pid
  date '+%Y-%m-%d %H:%M:%S' > $OUT/$b/started
  sleep 5
done

i=0
for b in $BENCHES; do
  wait "${pids[$i]}"; rc=$?
  echo "$rc" > $OUT/$b/exit
  date '+%Y-%m-%d %H:%M:%S' > $OUT/$b/ended
  echo "$(stamp) end $b exit $rc"
  i=$((i + 1))
done

if [ -n "$COMPARE" ]; then
  kill -CONT "$COMPARE" && echo "$(stamp) resumed run_compare.py pid $COMPARE"
fi
echo "$(stamp) all done"
