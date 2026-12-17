# Area v2：AIG 面積與深度最佳化

給定一個電路，這套流程會找出不同深度限制下、AND 節點數最少的已知 AIG，交付整條 Pareto 前緣。每個交付的 AIG 都會與原始 truth table 做組合等價檢查（CEC）。完整流程從 [tools/run_flow.py](tools/run_flow.py) 執行。

## 快速開始

以下指令都在 **WSL 的專案根目錄**執行。需要 Python 3，以及專案固定版本的 Berkeley ABC（`ff1075f9`）。預設執行檔是 `/opt/abc-ff1075f9/abc`，同一目錄需有 `abc.rc`。若 ABC 安裝在其他位置，將環境變數 `ABC` 設為該執行檔的絕對路徑。

**先用一題確認串接。** 這個例子只用一個 Area worker，每輪給 Area 15 秒，Delay 從每個起點執行一個步驟，使用已調校的 recipes。

```sh
python3 area/area_v2/tools/run_flow.py --bench ex278 --out runs/ex278_smoke \
  --workers 1 --rounds 2 --area-seconds 15 --delay-steps 1 --no-extra-moves
```

**跑全部 15 題。** 預設逐題讀取組員的初始 AIG 與第一輪 Delay 交付，每題執行兩輪 Area–Delay。每輪 Area 使用兩個 worker，時間預算為 1800 秒。結構篩選、Delay 與最終驗證另計時間。每次執行的 `--out` 都要指定尚未存在的目錄。

```sh
python3 area/area_v2/tools/run_flow.py --out runs/area_delay_01
```

若要連初始合成一起重跑，加上 `--from-truth`。例如只重建 ex275 並執行一輪：

```sh
python3 area/area_v2/tools/run_flow.py --bench ex275 --from-truth \
  --rounds 1 --out runs/ex275_from_truth
```

## 一題怎麼跑

1. **取得起點。** 預設的 15 題取自 `data/pipeline/split.csv` 的 test 集，從 `area/data/github_in/<bench>/` 讀取 AIG。`--from-truth` 會改從 `benchmarks/truth/<bench>.truth` 呼叫組員的初始合成流程，再跑第一次 Delay，兩者的結果一起進入結構篩選。
2. **每題做一次結構篩選。** 預設 `--screen live` 同時讀取已驗證的快照，並從 truth table 嘗試分組 ROM、旋轉對稱、可互換輸入與算術結構，以及 screen v3 的遞迴 Shannon／Davio 分解（見下方「結構篩選擴充」）。新增起點必須通過 CEC、不能和已有的起點是同一個 AIG，且沒有原始起點在深度和面積兩項都至少一樣好。若沒有候選符合，直接用原始起點。`--screen cached` 可略過即時建構，只使用原始起點與快照。
3. **Area 壓面積。** v2b 使用既有 kNN 訓練資料（`k=5`），根據本輪收益與耗時更新動作排序，目標是將 40% 的 worker 時間用於最淺層、面積最小的起點。一般執行無須重新訓練。每輪在 `--area-seconds`（預設 1800 秒）到期，或沒有可做的動作時（都試過，或放不進剩餘時間）自動結束；`online.py` 單獨執行時的 `--deadline` 預設也是 1800 秒。
4. **Delay 拉低深度，合併後再跑下一輪。** 使用組員的 `delay/delay_ver1/delay_budget.py`，不做任何修改（main 上另有 ver2、ver3，這裡沒有採用）。Delay 接收 Area 前緣與另外記錄的較淺結果。每個起點預設最多走五步；選下一步時，面積上限為該起點的 110%。若某個 recipe 超出此上限，卻改善整體前緣，仍會在通過 CEC 後保留。合併後的前緣就是下一輪 Area 的輸入。

**重複的 AIG。** 起點與搜尋結果都用 AIG 本體判斷是否重複：只比對檔頭、輸出與 AND 段。ABC 寫檔時會把時間寫進註解，比對整個檔案會漏掉同一個 AIG 的副本，例如快照與即時篩選各產生一份，或組員的 `delay_*` 與 `init_*` 內容相同。A/L 相同但結構不同的 AIG 會保留。

## 結構篩選擴充 screen v3（2026-12-18 起預設開啟 `shannon,davio`）

`tools/screen_solver.py` 從完整多輸出 truth table 遞迴建構更多功能等價的 AIG，`tools/tt.py` 提供共用的 truth table 運算。每個方法可單獨開關。`run_flow.py`、`run_area_round.py` 與 `structure_screen.py` 預設開啟 `shannon,davio`；加 `--screen-methods none`（`structure_screen.py` 為 `--methods none`）就與原本的篩選逐位元組相同（已對 337d609 的 `structure_screen.py` 比對 6 題）。

**預設 `shannon,davio` 做什麼。** 原版篩選之外，每題再從 truth table 建一批候選：
1. 基礎建構：整張表的共享 mux tree（兩種變數順序）與分組 ROM（chunk 3）。原版只把 ABC 前最好的 ROM 送去編譯，這裡全部送進 `&dc3`。
2. 遞迴切割：依低成本指標挑 2 個變數 x，算出 `F0 = F|x=0`、`F1 = F|x=1`、`D = F0 ^ F1`，三者各自再遞迴一層（共 2 層），最底層用基礎建構。
3. 每個輸出各自挑重組方式：`MUX(x, F0, F1)`、`F0 ^ (x & D)` 或 `F1 ^ (~x & D)`，以全部輸出合計的唯一 AND 數決定（同一個 AIG builder，子結構會共用）。
4. 每個候選先對全部列模擬驗證，再走原流程：`strash → CEC → &dc3 → CEC`，兩個版本各自判定；與既有起點重複或被原始輸入支配者不加入。

15 題實測（相對原版篩選）：5 題的 front 多出新點，例如 ex262 1626/15（原 2042）、ex273 9477/20（原 10887）、ex212 282/12（原 296）、ex226 28095/23（原 28324）；淨 ΔQ×1e3 +80.6。成本是每題平均多約 18 秒建構，另加 ABC 編譯與兩次 CEC（大電路約 1 分鐘）；60 秒上限（`--screen-seconds`）只有 ex226、ex293 會碰到。

| 方法 | 內容 |
|---|---|
| `shannon` | 依低成本指標選切割變數，遞迴合成 F0、F1，`MUX(x, F0, F1)` 重組 |
| `unate` | 切割重組時，正／負單調輸出改用 `F0 \| (x & F1)`、`F1 \| (~x & F0)` |
| `davio` | 切割重組時另建 `F0 ^ (x & D)`、`F1 ^ (~x & D)`，D 也遞迴合成 |
| `ofd` | 輸出函數依賴：`Y = H(B)`，B 為 1–3 個其他輸出，無環 |
| `dsd` | 不相交支撐分解 `G(U) op H(V)`，op 為 AND、OR、XOR |
| `acd` | Ashenhurst–Curtis：bound set 的子表分類編碼，含互補極性合併 |
| `symmetry` | 自對偶、固定遮罩 `F(X^M) = F(X)^C`、反轉／半邊交換的輸入輸出置換 |
| `near` | 成對輸入（及全部輸入）的近似自對偶 G，加上完整修正 `E = F ^ G` |
| `legacy_sub` | 在子表重新檢查原有的旋轉、可互換輸入、算術與 ROM |

其他設定（`all` 或逗號分隔的名稱；只寫 `base` 時只用 v3 的基礎建構，供歸因比較）：

```sh
python3 area/area_v2/tools/run_flow.py --out runs/default                       # 預設 shannon,davio
python3 area/area_v2/tools/run_flow.py --out runs/original --screen-methods none # 原版篩選
python3 area/area_v2/tools/run_area_round.py prepare --bench ex297 --out <dir> --screen-methods shannon,davio,dsd
```

篩選層級的評估與測試：

```sh
python3 area/area_v2/tools/test_screen_solver.py -v          # ABC=<abc 執行檔> 時另跑 CEC 測試
python3 area/area_v2/tools/screen_eval.py --out <dir> --bench ex265 ex275 --configs off shannon all -j 4
```

工作交付表、實測結果與尚未執行的項目見 [SCREEN_V3.md](SCREEN_V3.md)。

## 只跑 Area 一輪（不接 Delay）

`tools/run_area_round.py` 用和 `run_flow.py` 相同的起點與 Area 參數只跑一輪 Area，不載入 Delay 模組。`prepare` 做結構篩選並列出起點，`area` 執行 `online.py`：

```sh
python3 area/area_v2/tools/run_area_round.py prepare --bench ex297 --out area/area_v2/data/redo/area_round
python3 area/area_v2/tools/run_area_round.py area --bench ex297 --out area/area_v2/data/redo/area_round
```

結果圖用 Windows 的 Python（需要 matplotlib）在專案根目錄產生，輸出到 `area/charts/area_round/`。圖上的競賽最佳線取自 `results/pareto_tables`，只作參考，策略本身不讀。

```sh
py area/area_v2/tools/area_round_report.py     # summary.md、summary.csv、curves.png、process.png
py area/area_v2/tools/animate_area_round.py    # process.html：逐一播放每個 action
```

## 怎麼讀結果

先開啟 `<out>/<bench>/front.csv`。每列是一個實際可交付的 AIG，`L` 是邏輯深度，`A` 是 AND 節點數，`aig` 是相對於 `<out>` 的檔案路徑，`cec=ok` 表示該檔案已通過等價檢查。若規格要求深度最多 20 層，就從 `L <= 20` 的列挑 `A` 最小者。

| 想查什麼 | 在輸出目錄中查看 |
|---|---|
| 最終可交付的電路 | `handoff/<bench>_<三位數深度>.aig` |
| 哪個結構候選通過 CEC，面積與深度是多少 | `<bench>/screen.csv`（即時篩選時產生） |
| 上一輪的哪些 AIG 成為本輪起點 | `<bench>/roundN/inputs.csv` |
| Area 單獨的結果，以及接完 Delay 的結果 | `<bench>/roundN/area/front.csv` 與 `<bench>/roundN/front.csv` |
| 每個 Delay 起點嘗試與成功的 recipe 次數 | `<bench>/roundN/delay/recipes.csv` |
| 本次使用的參數與 ABC 執行檔雜湊 | `run.json` |

## 需要的本機資料（不在 git 裡）

`.gitignore` 排除了 `area/area_v2/data/` 與 `area/area_v2/docs/`。從 GitHub 取得的版本要先放入下列資料才能執行：

| 位置 | 用途 |
|---|---|
| `area/area_v2/data/pipeline/split.csv` | 85 題 train／validation 與 15 題 test 的分組，所有工具都會讀 |
| `area/area_v2/data/redo/stages/`（`S2.csv`、`S3.csv`、`snapshots.csv`） | kNN 的訓練結果，`online.py --pool` 的預設位置 |
| `area/data/github_in/<bench>/` | 15 題的起點：組員的 `out/*/pareto` 與當時的 `delay_output_aig/`。main 已把後者移到 `delay/delay_ver2/output_aig/` 並更新內容，這裡用的是更新前的版本 |
| `area/area_v2/docs/` | 策略文件 `area_strategy.pdf`、實驗紀錄 `strategy_check.pdf` 與交接紀錄 `flow_handoff.md` |

## 驗證範圍

15 題均已通過 v2b 起點載入測試。ex275、ex278 另跑過每輪 Area 15 秒的兩輪串接；其中 ex278 第一輪留下的 12 個點全部進入第二輪，最後交付 11 個通過 CEC 的點。ex275 也驗證過從 truth table 重新合成到交付。

Area 單輪（結構篩選後跑 v2b，2 個 worker、1800 秒，不接 Delay）已在 15 題量測。每題都跑到 1800 秒才停，沒有提早收斂。相對組員的原始起點，ΔQ×1e3 總和從只跑 v2b 的 7325 提高到 10231，主要來自有結構起點的 8 題（1412 → 4186）。15 題各跑兩輪、每輪 Area 1800 秒的完整成績尚未量測。

實驗數據與執行目錄見本機的 `docs/flow_handoff.md`；演算法與正式流程見本機策略文件 `docs/area_strategy.pdf` 的第 7–9 節。
