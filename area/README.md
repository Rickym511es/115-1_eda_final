# Area：AIG 面積最佳化

給定一個電路的一組起點 AIG，Area 在不改變功能的前提下減少 AND 節點數，交付不同深度下面積最小的 Pareto 前緣。每個交付的 AIG 都會與原始 truth table 做組合等價檢查（CEC）。只用 Berkeley ABC 的指令；程式決定在哪個 AIG 上、跑哪個指令、跑多久、留下哪些結果。

舊版 v10（`curve.py` 流程）整包移到 [v10/](v10/README.md)，只作參考。

## 目錄

| 位置 | 內容 |
|---|---|
| `online.py` | Area 搜尋本體：每一步挑一個（AIG, action, seed）交給 ABC，結果通過 CEC 後加入 archive |
| `library.py` | 13 個 action（由 9 個 ABC 指令組成）、品質函數 Q、資料位置 |
| `pool/` | kNN 的訓練資料（`snapshots.csv`、`S2.csv`、`S3.csv`）與 100 題的 train／validation／test 分組（`split.csv`），已在 git 裡，不用重新訓練 |
| `structural_roots/v1/` | 已驗證的結構起點快照（乘法、平方、旋轉等） |
| `tools/structure_screen.py`、`tools/screen_solver.py` | 結構篩選：從 truth table 建構功能等價的 AIG 當額外起點 |
| `tools/run_area_round.py` | 只跑 Area 一輪（結構篩選 + `online.py`），不載入 Delay |
| `tools/run_compare.py` | 排程器比較實驗：同一批起點下 kNN、action-only、random、exhaustive |
| `tools/area_round_report.py`、`tools/animate_area_round.py` | 結果表、圖與逐步播放的動畫 |
| `tools/run_flow.py` | Area 與組員 Delay 模組的多輪串接（串接不屬於 Area 的範圍，這裡只保留可執行的版本） |

## 需要什麼

以下指令都在 **WSL 的專案根目錄**執行。需要 Python 3，以及專案固定版本的 Berkeley ABC `ff1075f9`。預設執行檔是 `/opt/abc-ff1075f9/abc`，同一目錄需有 `abc.rc`；若 ABC 在其他位置，把環境變數 `ABC` 設為該執行檔的絕對路徑。所有實驗都用這一版 ABC，不要換成較新的 upstream。

起點 AIG 不在 git 裡。直接執行 `online.py` 時用 `--input-dir` 指定一個放 `*.aig` 的資料夾即可，例如組員的 `out/<size>/<bench>/pareto/`。

## 只跑 Area 一輪

最終版本是 v2b：kNN 排程（`k=5`）、以本輪實際收益修正預測（`--memory`）、不加固定成本（`--overhead 0`）、40% 的 worker 時間保留給最淺層面積最小的起點（`--root-quota 0.4 --root-smallest`）。預設 2 個 worker、一輪 3600 秒；沒有可做的動作時（都試過，或放不進剩餘時間）提早結束。

```sh
python3 area/online.py --bench ex276 --input-dir out/small/ex276/pareto --out runs/ex276_area \
  --scheduler knn --k 5 --memory --overhead 0 --root-quota 0.4 --root-smallest
```

結果在 `runs/ex276_area/front.csv`（每列一個通過 CEC 的 AIG，`L` 深度、`A` AND 數），全部結果在 `nodes.csv`，每個動作在 `actions.csv`。

要連結構篩選一起跑（15 題的起點預設讀本機的 `area/data/github_in/<bench>/`）：

```sh
python3 area/tools/run_area_round.py prepare --bench ex297 --out area/data/redo/area_round
python3 area/tools/run_area_round.py area --bench ex297 --out area/data/redo/area_round
```

結果圖用 Windows 的 Python（需要 matplotlib）在專案根目錄產生，輸出到 `area/charts/area_round/`。圖上的競賽最佳線取自 `results/pareto_tables`，只作參考，策略本身不讀。

```sh
py area/tools/area_round_report.py     # summary.md、summary.csv、curves.png、process.png
py area/tools/animate_area_round.py    # process.html：逐一播放每個 action
```

**重複的 AIG。** 起點與搜尋結果都用 AIG 本體判斷是否重複：只比對檔頭、輸出與 AND 段。ABC 寫檔時會把時間寫進註解，比對整個檔案會漏掉同一個 AIG 的副本。A/L 相同但結構不同的 AIG 會保留。

## 結構篩選（screen v3）

每題在搜尋前做一次。原版篩選從 truth table 嘗試分組 ROM、旋轉對稱、可互換輸入與算術結構；screen v3（`tools/screen_solver.py`，`tools/tt.py` 提供 truth table 運算）再加三個方法，預設全開：

| 方法 | 內容 |
|---|---|
| `shannon` | 依低成本指標選 2 個切割變數 x，遞迴合成 `F0 = F\|x=0`、`F1 = F\|x=1`（共 2 層，最底層用整表 mux tree 或分組 ROM），以 `MUX(x, F0, F1)` 重組 |
| `davio` | 重組時另建 `F0 ^ (x & D)`、`F1 ^ (~x & D)`，`D = F0 ^ F1` 也遞迴合成；每個輸出各自挑 AND 數最少的重組 |
| `legacy_sub` | 在切割產生的子表上重新檢查原有的旋轉、可互換輸入、算術與 ROM |

每個候選先對全部列模擬驗證，再走 `strash → CEC → &dc3 → CEC`，兩個版本各自判定；與既有起點重複，或被原始起點在深度和面積兩項都支配者，不加入。`--screen-methods none`（`structure_screen.py` 為 `--methods none`）就是原版篩選。branch `area-screen-v3` 上另有 unate、輸出依賴、DSD、ACD、對稱與近似對稱，沒有效果，已刪除（保留在該 branch 的歷史裡）。

篩選層級的效果（ABC ff1075f9，每題 60 秒上限，相對原版篩選的 ΔQ×1e3，`tools/screen_eval.py`）：

| 設定 | validation 17 題 | test 15 題 |
|---|---|---|
| `shannon` | +1.1（3 題變好） | +0.0 |
| `shannon,davio` | +7.4（4 題） | +56.4（2 題） |
| `shannon,davio,legacy_sub`（預設） | +20.6（6 題） | +25.6（3 題） |

沒有任何一題變差。是否保留 `legacy_sub` 只看 validation；test 只量測。test 上 ex273 從 +50.2 降到 +6.8：遞迴時每個子表只依 AND 數留 3 個解，`legacy_sub` 找到 AND 較少但深很多的子解（約 46 層），把原本 20 層的候選擠掉了。

```sh
python3 area/tools/test_screen_solver.py -v          # ABC=<abc 執行檔> 時另跑 CEC 測試
python3 area/tools/screen_eval.py --out <dir> --bench ex265 ex275 --configs off shannon+davio all -j 4
```

## 排程器比較

`tools/run_compare.py` 在 15 題 test 上比較四種排程：v2b（kNN）、action-only（同樣設定、不找鄰居）、random、exhaustive。每題先做一次結構篩選，四種排程用同一批起點，每次 2 個 worker、3600 秒，各跑 3 次（第 r 次用 `--seed r` 與 `--seed-offset 10*(r-1)`）。

```sh
python3 area/tools/run_compare.py prepare --out area/data/compare
setsid nohup python3 area/tools/run_compare.py run --out area/data/compare \
  > area/data/compare/run.log 2>&1 < /dev/null &
python3 area/tools/run_compare.py status --out area/data/compare
```

## Area 與 Delay 串接（run_flow.py）

`tools/run_flow.py` 逐題執行多輪 Area–Delay：Area 的前緣交給組員的 `delay/delay_ver1/delay_budget.py`（不做修改），合併後的前緣成為下一輪 Area 的起點。每輪 Area 的時間由 `--area-seconds` 決定（預設 1800 秒）。串接與 Delay 版本的選擇不屬於 Area 的範圍。

```sh
python3 area/tools/run_flow.py --bench ex278 --out runs/ex278_smoke \
  --workers 1 --rounds 2 --area-seconds 15 --delay-steps 1 --no-extra-moves
python3 area/tools/run_flow.py --out runs/area_delay_01
```

| 想查什麼 | 在輸出目錄中查看 |
|---|---|
| 最終可交付的電路 | `handoff/<bench>_<三位數深度>.aig` |
| 哪個結構候選通過 CEC，面積與深度是多少 | `<bench>/screen.csv` |
| 上一輪的哪些 AIG 成為本輪起點 | `<bench>/roundN/inputs.csv` |
| Area 單獨的結果，以及接完 Delay 的結果 | `<bench>/roundN/area/front.csv` 與 `<bench>/roundN/front.csv` |
| 本次使用的參數與 ABC 執行檔雜湊 | `run.json` |

## 本機資料（不在 git 裡）

`.gitignore` 排除 `area/data/`、`area/docs/`、`area/charts/` 與 `area/v10/` 的資料和文件。`pool/` 由 `tools/export_pool.py` 從本機的 `area/data/redo/stages/` 匯出，路徑欄位改成相對路徑；`online.py` 只讀其中的數值欄位。

| 位置 | 用途 |
|---|---|
| `area/data/github_in/<bench>/` | 15 題的起點：組員的 `out/*/pareto` 與當時的 `delay_output_aig/`（所有 test 結果都用這一份） |
| `area/data/pipeline/roots/<bench>/` | 85 題 train／validation 的起點 |
| `area/data/redo/` | 訓練與各階段實驗的原始結果 |
| `area/docs/` | 策略文件 `area_strategy.pdf`、實驗紀錄 `strategy_check.pdf`、結果整理 `area_results.pdf` |
