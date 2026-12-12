# 壓 Delay 模組說明（ver3）

EDA 導論期末專題 · IWLS 2026 Programming Contest（AIG area–delay Pareto）

給一批 AIG，在**每個電路的面積不超過它自己原本的 110%** 的條件下，把深度（level）壓到最低，
輸出每題一條新的 Pareto 曲線，交給壓面積的組員。

ver3 和舊版用的是**同一套最佳化方法**（10 組配方 + 7 個 extra moves + plateau），
差別在：**ver2 加入「哪些電路要做」和「最多做多久」**，大幅縮短執行時間；
**ver3 再加入 `keep_candidates`**：搜尋中產生的 AIG 只要能改善 Pareto 就保留（見 4.3）。

---

## 1. 檔案

| 檔案 | 用途 |
|---|---|
| `delay_budget_ver3.py` | 主程式：在面積預算內降深度，輸出 handoff 資料夾、分數和圖 |
| `delay_recipes.csv` | 10 組調好的配方（就是 `tune_report/pareto.csv`，檔名不同而已） |
| `select_inputs.py` | 整理輸入（取 Pareto、CEC、改名）／合併多次結果、算分、畫圖 |

三個檔案放在同一個資料夾（例如 `~/iwls/`），預設的 ABC 位置是 `~/iwls/abc/abc`、
truth table 在 `~/iwls/contest/benchmarks/truth/`。

> 如果出現 `FileNotFoundError: delay_recipes.csv`：
> `cp tune_report/pareto.csv delay_recipes.csv`

---

## 2. 最快上手

```bash
cd ~/iwls
# ① 整理同學的初始 AIG（檔名要以題號開頭，例如 ex275_xxx.aig）
python3 select_inputs.py --inputs "team_repo/out/*/*/*.aig" --out team_init --workers 6

# ② 降深度（所有設定用程式裡 SETTINGS 的預設值）
python3 delay_budget_ver3.py --inputs "team_init/*.aig" --recipes delay_recipes.csv \
    --vbs contest/results/pareto_tables --report delay_out

# ③ 合併（可以合併多次結果）、算分、畫圖 → delay_final/ 就是要交出去的
python3 select_inputs.py --inputs "team_init/*.aig" "delay_out/handoff_10pct/*.aig" \
    --out delay_final --vbs contest/results/pareto_tables --workers 6
```

### 背景執行（跑很久時建議）

```bash
nohup python3 delay_budget_ver3.py --inputs "team_init/*.aig" --recipes delay_recipes.csv \
    --vbs contest/results/pareto_tables --report delay_out > delay_out.log 2>&1 &

tail -f delay_out.log                 # 看進度（Ctrl+C 只是離開 tail，不會停止程式）
ps aux | grep -c "[a]bc -c"           # >0 代表 ABC 還在跑
grep "descent done" delay_out.log     # 跑完會印出最佳化花了幾秒
```

電腦不能睡眠或關機；WSL 建議留一個視窗不要關。WSL 記憶體約 4 GB、又有超大題時，`--workers` 用 3。

---

## 3. 調整參數：SETTINGS 區塊

打開 `delay_budget_ver3.py`，**第 53～72 行左右**有一個 `SETTINGS` 區塊。
**改這裡的數字＝改預設值**，之後下指令就不用再打這些參數：

```python
SETTINGS = dict(
    budgets=[10],          # 面積上限（%），相對於每個輸入點自己的面積
    steps=5,               # 每個輸入點最多做幾步 greedy
    extra_moves=True,      # 是否也試 7 個 EXTRA_MOVES
    extra_max_area=20000,  # 面積超過這個值的電路不用 EXTRA_MOVES（太慢）
    plateau=2,             # 最多連續幾步「深度不變、面積變小」
    ls_time=3,             # EXTRA_MOVES 裡 &deepsyn / &rewire 的秒數
    timeout=120,           # 單次 ABC 執行的上限（秒）
    # ---- speed ----
    max_per_case=3,        # 大電路：每題只做最淺的 N 個點（0 = 全部做）
    full_below_area=3000,  # AND 數 ≤ 這個值的電路一律做
    time_limit=0,          # 整個最佳化階段的總時間上限（分鐘，0 = 不限）
    input_time=0,          # 每個輸入點最多幾秒（0 = 不限）
    workers=6,             # 同時跑幾個 ABC
)
```

**也可以不改檔案，直接在指令後面加參數**，指令的參數會蓋掉 SETTINGS 的值。
參數名稱就是把底線 `_` 換成 `-`，例如 `time_limit` → `--time-limit 60`。

### 3.1 參數總表

| SETTINGS | 指令參數 | 預設 | 意思 |
|---|---|---|---|
| `budgets` | `--budgets 10` | `[10]` | 面積上限 %。給多個（`--budgets 5 10`）會各跑一次，輸出 `handoff_5pct/`、`handoff_10pct/` |
| `steps` | `--steps 5` | 5 | 每個點最多 greedy 幾步 |
| `extra_moves` | `--extra-moves` / `--no-extra-moves` | 開 | 7 個額外的激進／先縮小再降深度指令 |
| `extra_max_area` | `--extra-max-area 20000` | 20000 | 超過這個 AND 數就不用 extra moves |
| `plateau` | `--plateau 2` | 2 | 允許連續幾步「level 不變、面積變小」 |
| `ls_time` | `--ls-time 3` | 3 | `&deepsyn` / `&rewire` 的秒數 |
| `timeout` | `--timeout 120` | 120 | 單次 ABC 的上限；超大題建議 300 |
| `max_per_case` | `--max-per-case 3` | 3 | 大電路每題只做最淺的 N 個點，0 = 全做 |
| `full_below_area` | `--full-below-area 3000` | 3000 | 小於等於這個 AND 數的點一律做 |
| `time_limit` | `--time-limit 60` | 0 | 總時間上限（分鐘） |
| `input_time` | `--input-time 120` | 0 | 每個點的時間上限（秒） |
| `keep_candidates` | `--keep-candidates` / `--no-keep-candidates` | 開 | 搜尋中產生的所有 AIG（包含超過面積上限、或沒被 greedy 選中的）都能進最後的 Pareto；見 4.3 |
| `workers` | `--workers 6` | 6 | 平行數 |

其他（不在 SETTINGS 裡）：

| 參數 | 意思 |
|---|---|
| `--inputs` | 輸入 AIG（加引號，可給多個），檔名要是 `ex2NN_LLL.aig` |
| `--recipes delay_recipes.csv` | 配方檔（必填，除非 `--plot-only`） |
| `--vbs contest/results/pareto_tables` | 算分並在圖上畫 VBS |
| `--report delay_out` | 輸出資料夾 |
| `--plot-only` | 不重跑，只用 `<report>/handoff_*pct/` 重新畫圖、算分 |
| `--abc` / `--rc` / `--truth` | ABC 執行檔、abc.rc、truth table 資料夾（預設在 `~/iwls/` 下） |

### 3.2 加速參數怎麼運作

**哪些點會被最佳化（`max_per_case` + `full_below_area`）**

每題的輸入點依 (level, area) 排序，最淺的是第 0 名。一個點會被最佳化，只要符合其中一個條件：

- 名次 < `max_per_case`（每題最淺的幾個），**或**
- 面積 ≤ `full_below_area`（小電路一律做）

為什麼小電路一律做：小電路做起來很便宜，而且「深但小」的點正是
「先用 `&deepsyn` 縮小、再拉回深度」這類 extra moves 的起點，常常會在快端產生新點。
v2 一開始沒有這條規則，15 題平均分從 35.34 掉到 34.05，加上之後回到 35.28。

**沒被選到的點不會消失**：它們照樣放進輸出的 Pareto 曲線，只是沒有被最佳化。

**順序**：先做每題最淺的點（最影響分數），同名次裡先做大電路（慢的先開始，各 worker 才會差不多同時結束）。

**時間上限（`time_limit`、`input_time`）**

- 到時間後**不再開始新的 ABC 指令**，已經找到的結果照樣做 CEC、寫檔、算分
- 每次 ABC 的 timeout 也會自動縮短成「剩下的時間」，不會超時太多
- 結束時 log 會印出 `N of M input runs were cut by the time limit`
- 因為最淺的點先做，時間到時被砍掉的通常是比較不重要的深端點

### 3.3 常用設定組合

| 情境 | 怎麼下 |
|---|---|
| 日常使用（推薦） | 直接用預設：`max_per_case=3`、`full_below_area=3000` |
| 還是太久 | `--full-below-area 1000`，或再加 `--time-limit 60` |
| 只給固定時間（例如 30 分鐘） | `--time-limit 30` |
| 非常趕、只想推快端 | `--max-per-case 1 --full-below-area 0 --time-limit 20` |
| 交卷前、時間充足、想拿滿 | `--max-per-case 0`（全部做，等同舊版，約 4.5 小時） |
| 超大題（ex226、ex273、ex297…） | 分開跑：`--timeout 300 --workers 3`，必要時加 `--time-limit` |
| 只想重畫圖 | `--plot-only --budgets 10 --report delay_out` |

例：

```bash
# 最多 60 分鐘，每個點最多 2 分鐘
python3 delay_budget_ver3.py --inputs "team_init/*.aig" --recipes delay_recipes.csv \
    --vbs contest/results/pareto_tables --report delay_out \
    --time-limit 60 --input-time 120

# 超大題分開放背景
nohup python3 delay_budget_ver3.py --inputs "team_init/ex226_*.aig" "team_init/ex273_*.aig" \
    "team_init/ex297_*.aig" --recipes delay_recipes.csv --timeout 300 --workers 3 \
    --vbs contest/results/pareto_tables --report delay_big > delay_big.log 2>&1 &
```

---

## 4. 方法（和舊版相同）

### 4.1 配方的來源（事前研究）

1. 掃描 53 個單一 ABC 指令 → 真正不同的行為約 36 種，歸納成 6 個家族
2. 組合矩陣（6 個降深度指令 × 9 個第二步指令）→「先降深度，再用 `&dch; &if -g` 收尾」最好
3. Optuna NSGA-II 調參（同時最小化 ΔLevel 與 ΔArea，200 次試驗）→ 10 組 Pareto 最佳配方 → `delay_recipes.csv`

### 4.2 每個輸入點的 greedy 下降

```
面積上限 = 這個點原本的面積 × 1.10
重複最多 steps 次：
    10 組配方 + 7 個 extra moves 全部試一次
    丟掉面積 > 上限的結果
    挑 level 最低的（同 level 挑面積小的）
    level 降了 → 接受
    level 沒降但面積小了 0.5% 以上 → 接受（plateau，最多連續 2 步）
    否則停止
```

- **面積上限是事後檢查**：可以大膽試激進的指令，超過 110% 的結果直接丟掉。
- **上限相對於原本的輸入點**，不是上一步，所以走幾步都不會超過 110%。
- **extra moves**：`&if -g -K 8`、`&sopb`、`&deepsyn`/`&rewire` 先縮小再 `&dch; &if -g`、`&dc2` 面積回收。

### 4.3 收尾

候選 = 原本的輸入點 + 每一步產生的點 + **搜尋中產生的所有 AIG**（`keep_candidates`，預設開）

> **keep_candidates**：greedy 每一步會試 17 個指令，以前只留下被選中的那一個，其他結果
> （超過 10% 的、或沒被選中的）全部丟掉。但這些結果有些其實能改善 Pareto front
> （例如某一層原本最小面積是 1200，被丟掉的結果在同一層只有 1150）。
> 現在它們都會進候選；**greedy 的路線仍然遵守 10% 規則**，只是最後取 Pareto 時多了這些點。
> 加入點只會讓分數不變或變高，而且不需要多跑任何 ABC（只多做幾次 CEC）。
> log 最後會印出最後曲線上有幾個點來自這些候選；`steps.csv` 不包含它們。

 → 每題取 Pareto → 新的點都做 CEC（和 truth table 比對）
→ 存成 `handoff_10pct/ex2NN_LLL.aig`。因為輸入點也在候選裡，**輸出不會比輸入差**。

---

## 5. 輸出

```
delay_out/
├── handoff_10pct/   # 交接用 AIG（ex2NN_LLL.aig，已通過 CEC）
├── summary.csv      # 各題分數、平均降幾層、平均面積變化
├── steps.csv        # 每一步的紀錄（哪個點、用了哪串配方、level/area）
└── plots/           # overview.png 與每題一張 Pareto 圖
```

終端機最後會印：

```
  budget   avg dL  avg dA%    score
   input                      xx.xx     ← 輸入的分數
     10%    -0.xx     x.xx    xx.xx     ← 降深度後的分數
```

---

## 6. 實驗結果

### 15 題（團隊初始 AIG）

| 版本 | 設定 | 平均分數 | 時間 |
|---|---|---|---|
| 舊版（A2+B2 合併） | 全部點都做 | 35.34 | 約 4.5 小時 |
| v2 初版 | `max_per_case=3`，沒有 `full_below_area` | 34.05 | 3439 秒（約 57 分鐘） |
| **v2** | `max_per_case=3`、`full_below_area=3000` | **35.28** | 看 log 的 `descent done` |

v2 和舊版逐題比較：小題有高有低（ex246 23.3 vs 22.5、ex276 69.0 vs 68.8、
ex282 10.2 vs 10.0、ex281 12.4 vs 12.7，其餘相同）；大題各低 0.1～0.6 分（只做 3 個點）。

### 4 題小測試（NTHU 輸入，45 個點，2 workers）

| 設定 | 時間 | 分數 |
|---|---|---|
| 舊版（全部做） | 390 s | 82.98 |
| **v3**（v2 + keep_candidates）（這 4 題都是小電路，所以 45 個點全做） | 393 s | **85.34** |
| `max_per_case=3`（未加 full_below_area） | 77 s | 82.98 |
| `max_per_case=1`（未加 full_below_area） | 24 s | 82.92 |
| `--time-limit 3`（未加 keep_candidates） | 181 s | 82.98 |

---

## 7. 注意事項

**結果有隨機性（約 ±0.5 分）**：`&deepsyn`、`&rewire` 是用「秒數」當上限，3 秒內能搜到哪裡
取決於電腦當下的負載，所以同樣的設定跑兩次結果會略有不同，可能變好也可能變差。
解法是**把多次結果用 `select_inputs.py` 合併**，每題自動取比較好的那條曲線，不會比任何一次差：

```bash
python3 select_inputs.py --inputs "old_full/*.aig" "delay_out/handoff_10pct/*.aig" \
    --out delay_merged --vbs contest/results/pareto_tables --workers 6
```

終端機最右邊 `MERGED` 欄是合併後的分數；某個來源沒有的題目顯示 0 是正常的。

**和壓面積模組反覆執行時**：每一輪都要把「這一輪的輸入、壓 delay 結果、壓面積結果」
用 `select_inputs.py` 合併後再進入下一輪，不要只把上一個模組的輸出傳下去。

**常見問題**

| 狀況 | 處理 |
|---|---|
| `FileNotFoundError: delay_recipes.csv` | `cp tune_report/pareto.csv delay_recipes.csv` |
| `matplotlib not installed` | `sudo apt install python3-matplotlib`（不影響 AIG 輸出） |
| `!! CEC FAILED` | 該點功能錯誤，不會寫進 handoff，其他結果照常 |
| 某題沒有變化 | 正常：該題可能已到 VBS 最低層，或 10% 預算內找不到更淺的結構 |
| 檔名不是 `ex2NN_LLL.aig` | 先用 `select_inputs.py` 整理 |
