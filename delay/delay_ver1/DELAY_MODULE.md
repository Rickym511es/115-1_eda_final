# 壓 delay 模組（delay_budget.py）

在**面積不超過輸入 110%** 的條件下，盡量降低每個 AIG 的 level（深度）。

## 檔案

| 檔案 | 用途 |
|---|---|
| `delay_budget.py` | 主程式 |
| `delay_recipes.csv` | 降深度配方（用 Optuna 調出的 10 組 ABC 指令序列），**必須跟程式一起放** |
| `select_inputs.py` | 整理／合併工具：統一命名、每題取 Pareto、做 CEC，加 `--vbs` 會順便算分並畫圖 |

## 環境需求

- Python 3、ABC（預設路徑 `~/iwls/abc/abc` 和 `~/iwls/abc/abc.rc`）
- truth table（預設路徑 `~/iwls/contest/benchmarks/truth`，CEC 驗證用）
- 畫圖需要 matplotlib（選用）；算分需要 `contest/results/pareto_tables`（選用）

路徑不同時，可以用 `--abc`、`--rc`、`--truth` 指定。

## 整體流程

```
同學的初始 AIG（任意命名，例如 team_repo/out/small/ex275/ex275_dsd__gdc2.aig）
      │  ① select_inputs.py：每題取 Pareto、CEC、改名成 ex2NN_LLL.aig
      ▼
team_init/
      │  ② delay_budget.py：面積上限 10% 下降深度（內部自動取 Pareto＋CEC）
      ▼
delay_out/handoff_10pct/
      │  ③ select_inputs.py --vbs：合併多次結果、算分、畫圖
      ▼
delay_final/          ← 交給壓面積的組員（圖在 delay_final/plots/）
```

## ① 整理輸入：select_inputs.py

`delay_budget.py` 只讀得懂 `ex2NN_LLL.aig` 這種檔名。其他命名的檔案（只要檔名以題號開頭），先用 `select_inputs.py` 整理：

```bash
python3 select_inputs.py --inputs "team_repo/out/*/*/*.aig" --out team_init --workers 6
```

- `out/*/*/*.aig` 的三層對應 `out/規模/題號/檔案.aig`；資料夾層數不同時要調整
- 每題只保留 Pareto 點（其他的電路又深又大，不值得處理），並做 CEC
- 若出現 `CEC FAILED`，代表該檔案功能有誤，不會被使用；細節在 `team_init_manifest.csv`

## ② 降深度：delay_budget.py

```bash
python3 delay_budget.py --inputs "team_init/*.aig" \
  --recipes delay_recipes.csv --budgets 10 \
  --extra-moves --plateau 2 --steps 5 \
  --workers 6 --report delay_out \
  --vbs contest/results/pareto_tables        # 選用：印出比賽分數、畫圖時加上 VBS
```

| 參數 | 意思 |
|---|---|
| `--budgets 10` | 面積上限：每個電路最多比**它自己的輸入**大 10% |
| `--extra-moves` | 除了配方，另外嘗試激進降深度、以及「先 `&deepsyn` 縮小再降深度」等指令 |
| `--extra-max-area 20000` | 面積超過這個值的電路，自動不用 extra moves（避免超大題太慢），預設 2 萬 |
| `--plateau 2` | 允許最多連續 2 步「深度不變、面積變小」，省下的預算可以換取之後的降深度 |
| `--steps 5` | 每個電路最多連續最佳化 5 步 |
| `--timeout 120` | 每次 ABC 執行的時間上限（秒）；超大題建議改成 300 |
| `--plot-only` | 不重新最佳化，只用已經跑好的結果重新畫圖、算分 |

**輸出**：`delay_out/handoff_10pct/`（每題的 Pareto 曲線，新電路都通過 CEC，且因為包含原本的輸入點，一定不會比輸入差）、`summary.csv`（分數）、`steps.csv`（每一步記錄）、`plots/`（Pareto 圖）。

只想處理部分題目時，`--inputs` 可以列多個路徑，例如 `--inputs "team_init/ex275_*.aig" "team_init/ex276_*.aig"`。

## ③ 合併結果並畫圖：select_inputs.py --vbs

把多次執行（或不同模組）的結果合併成一條曲線，每題只留 Pareto 點、重新做 CEC，並畫出 Pareto 圖：

```bash
python3 select_inputs.py --inputs "delay_team_A/handoff_10pct/*.aig" \
  "delay_team_A2/handoff_10pct/*.aig" "delay_team_B2/handoff_10pct/*.aig" \
  --out delay_final --vbs contest/results/pareto_tables --workers 6
```

- `delay_final/`：合併後的 AIG，要交出去的就是這個資料夾
- `delay_final/plots/`：`overview.png`（所有題目總覽）和每題一張圖；紅色粗線是合併結果，虛線是各來源，黑線是 VBS
- 終端機會印出各來源與合併後（`MERGED` 欄）的分數；某來源沒有的題目顯示 0 是正常的
- 想把初始 AIG 一起畫成對照，在 `--inputs` 多加 `"team_init/*.aig"`

### select_inputs.py 參數

| 參數 | 意思 |
|---|---|
| `--inputs` | 一個或多個路徑（加引號），檔名需以題號開頭 |
| `--out` | 輸出資料夾，檔案會被改名成 `ex2NN_LLL.aig` |
| `--cases ex260 ex265 …` | 只處理指定的題目 |
| `--vbs` | 加上後會印出分數、在 `<out>/plots/` 畫 Pareto 圖 |
| `--no-cec` | 跳過 CEC（不建議） |
| `--workers` | 平行數量 |

## 執行時間與長時間執行

- 小題（面積幾百以內）：每題幾十秒到幾分鐘
- 大題（幾千）：每題 10～30 分鐘
- 超大題（幾萬，例如 ex226、ex273、ex297）：每題可能 1 小時以上

超大題建議分開、放背景跑；WSL 記憶體只有 4GB 左右時，`--workers` 用 3：
```bash
nohup python3 delay_budget.py --inputs "team_init/ex226_*.aig" "team_init/ex273_*.aig" "team_init/ex297_*.aig" \
  --recipes delay_recipes.csv --budgets 10 --extra-moves --plateau 2 --steps 5 --timeout 300 \
  --vbs contest/results/pareto_tables --workers 3 --report delay_big > delay_big.log 2>&1 &
```
用 `tail delay_big.log` 查看進度，`ps aux | grep -c "[a]bc -c"` 確認還在跑。電腦不能睡眠或關機。

## 實驗結果（6 題開發集、25 個電路、面積上限 10%）

| 版本 | 平均降幾層 | 平均面積變化 | 比賽分數 |
|---|---|---|---|
| 輸入 | — | — | 26.2 |
| 只用配方 | −2.64 | +2.9% | 37.2 |
| ＋ `--extra-moves` | −3.04 | +1.2% | 38.3 |
| ＋ `--extra-moves --plateau 2` | −3.24 | −5.7% | **40.7** |

## 分工上的注意

- 本模組主要改善曲線**快的那端**（最低的幾層）。很多題目最快的層數已經等於 VBS，無法再降
- 在不加深的前提下，本模組也會順便壓面積，所以交出去的快端面積已經處理過一輪
- 曲線**深的那端**（例如 ex200 的 VBS 延伸到 L70，但我們的曲線停在 L21 附近）是壓面積模組最能發揮的地方
- 兩個模組反覆執行時，每一輪都要用 `select_inputs.py` 把「這一輪的輸入、壓 delay 結果、壓面積結果」合併，再進入下一輪，不能只把上一個模組的輸出傳下去
