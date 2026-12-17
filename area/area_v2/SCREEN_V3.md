# Screen v3 工作交付表（IWLS 2026｜擴充 AIG Structure Screen）

分支 `area-screen-v3`（自 `area` 的 337d609 分出）。日期 2026-12-17。

## 摘要

- **實作**：`tools/tt.py`（truth table 運算）與 `tools/screen_solver.py`（遞迴 `solve()`，9 個可開關方法），接到 `structure_screen.py`、`run_flow.py`、`run_area_round.py`。預設關閉，關閉時與 337d609 的原版篩選逐位元組相同。
- **測試**：`test_screen_solver.py` 37 項全部通過，包含 ≤3 輸入的 278 個單輸出函數窮舉、固定 seed 多輸出、ABC CEC 與損壞候選；每個 detector 都有實際命中。
- **正確性**：評估中 v3 共送出 856 個候選（training 424、validation 189、test 243），raw 與 `&dc3` 兩個版本全部通過 CEC，送 ABC 前的全列模擬驗證失敗 0 次。
- **篩選層級收益**（screen 直接收益 `Q(I∪S) − Q(I)`，ΔQ×1e3，相對原版 screen）：

| 資料 | 題數／原始輸入 | 設定 | 淨增益 | 改善／持平／退步 |
|---|---|---|---|---|
| training | 9／proxy | `all` | +424.8 | 7／2／0 |
| training | 9／proxy | `shannon+davio`（單項最佳） | +407.7 | 8／1／0 |
| validation | 8／proxy | **`shannon,unate,davio,dsd,acd,legacy_sub`**（選定） | **+500.3** | 5／3／0 |
| validation | 8／proxy | `all` | +448.0 | 5／3／0 |
| test | 15／組員實際輸入 | **選定設定（事先固定）** | **+55.2** | 5／10／0 |
| test | 15／組員實際輸入 | `all`（參考） | +48.9 | 3／12／0 |

- **test 的實際幅度很小**：淨增益 +55.2 是原版 screen 收益（3111.1）的 1.8%。最低 AND 只在 ex226（28324 → 28092，−0.82%）與 ex200（3504 → 3503）下降；15 題在 L ≤ L0 的最佳 AND 都沒有變，新增點全部在 L0 之後。training／validation 用的是較弱的 proxy 輸入，收益明顯偏高。
- **收益來源**：只量到建構（篩選）本身。新的基礎建構（mux tree 兩種順序加 ROM-3，全部送進 `&dc3`，不只送 ABC 前最好的那個）就占了 test 收益的 41%（`base` +22.5）。分解方法裡 Davio 與 DSD 最有用，unate、ACD、legacy_sub 小幅正向；OFD、symmetry、near 在 training 9 題全部為 0。
- **受阻**：v2b 的 1800 秒 Area search 缺本機 kNN pool 與 split，後續搜尋收益、總收益與相同總時間比較都沒有執行（第 6 節）。
- **建議**：程式預設維持關閉。在 WSL 做搜尋層級比較時，用選定設定 `--screen-methods shannon,unate,davio,dsd,acd,legacy_sub --screen-seconds 60`；確認搜尋後仍有收益再改預設。OFD、symmetry、near 保留為開關，不建議預設啟用。

## 1. 環境與基準（Step 0）

| 項目 | 內容 |
|---|---|
| 呼叫路徑 | `benchmarks/truth/<bench>.truth` → `structure_screen.candidates()`（＋本次的 `extended_candidates()`）→ `compile_job()`：`read_blif; strash` → `&cec -t` 對 truth table → `&dc3` → 再 `&cec -t` → `run_flow.structural_starts()` 以 `lib.aig_hash` 去重、以原始輸入支配規則過濾 → `round1/inputs` → `online.py`（v2b） |
| PI／PO 位序 | truth 檔每列一個 PO（第 0 列為 PO0）；最右字元為第 0 列；列索引 bit j 為 PI j。`tt.read_truth` 與原 `table()` 相同，BLIF 的 `n1..nN` 依序對應 PI0..PIn-1 |
| 常數與反相 | AIG literal = 2·node + 反相位元；0、1 為常數。所有 NOT 在 `tt.neg` 以 2^k 位元遮罩處理 |
| 去重與支配 | 沿用 `run_flow.structural_starts`：同一 AIG 本體（`aig_hash`）不重複；若有原始輸入 `L_in ≤ L` 且 `A_in ≤ A`，新候選不加入 |
| ABC | 本機為 Windows 版 ABC，commit `5c246cfb`（`abc.exe` SHA-256 `f476eb9c…`，取自 Codex 先前建立的 `abc-env`）。專案正式版本為 WSL 的 `ff1075f9`。本次所有比較使用同一個執行檔，但數值可能與 WSL 結果略有差異 |
| Python | CPython 3.13.17（可攜版，同上 `abc-env`）。本機沒有 WSL、系統 git 與系統 Python |
| 資料切分 | `data/pipeline/split.csv` 不在 git 中，本機也沒有。已知角色取自 `structure_screen.py`：train = ex206 ex207 ex211 ex213 ex214 ex215 ex218 ex219 ex295 ex296 ex298 ex299；validation = ex216 ex217 ex227；test = 15 題（`src/gen_initial.py` 的 `TEST_SET`）。其餘 70 題角色未知，只會是 train 或 validation |
| 原始輸入 I | test：組員的 `out/<類別>/<bench>/pareto/*.aig`（`area/data/github_in` 不在本機；該處另含較舊的 `delay_output_aig`，此處缺）。非 test：固定 ABC 配方產生的 proxy 輸入（`collapse`／`muxes`／`sop; fx` × `dc2`／`compress2rs`／`dc2; balance`／`resyn2`），標記為 proxy |
| 計時 | `build_seconds`（候選建構）與 `compile_seconds`（ABC 編譯＋兩次 CEC）分開記錄；v3 每題預設時間上限 60 秒，頂層各方法平分剩餘時間 |
| 隨機性 | 沒有 seed。v3 在時間上限內是決定性的；命中時間上限時，結果會隨機器速度而變 |
| 原版重現 | 全部方法關閉時，`candidates()` 與 337d609 的 `structure_screen.py` 對 ex265、ex275、ex212、ex278、ex297、ex226 產生的候選（含 BLIF 全文）完全相同 |

基準記錄（原版 screen，ABC `5c246cfb`；候選格式為「種類 設定 raw A/L → &dc3 A/L，兩版 CEC，BLIF hash」；完整資料在 `data/screen_eval/<組>/inputs/*.json` 與 `runs/*__off.json`）：

| 電路 | truth SHA-256 | 原始輸入 | 輸入點 (L,A) | 原版候選 | 建構秒 | 編譯秒 |
|---|---|---|---|---|---|---|
| ex265（8 入 4 出，小型多輸出） | 240c07510969 | proxy | 6 個，最淺 (8,70) | grouped plain-3：100/11 → 88/9，ok/ok，33a6f78a | 0.05 | 0.72 |
| ex211（training） | dca537745e3c | proxy | 6 個，最淺 (11,348) | grouped plain-3：479/15 → 277/10，ok/ok，238d796e | 5.43 | 4.31 |
| ex275（test） | 78de22a42a85 | 組員 pareto | (7,43)、(8,42) | grouped 68/10 → 46/8；count_rom 78/12 → 46/8；sqrt ×3（threshold 71/11 → 43/7），全部 ok/ok | 0.06 | 3.63 |
| ex297（test） | e781a8a1369d | 組員 pareto | 7 個，最淺 (16,40401) | 12 個：rotate 7813/58 → 7174/55、parallel 7953/39 → 7278/36、partial ×9、grouped，全部 ok/ok | 16.65 | 60.8 |

test 15 題的原版 screen 直接收益合計 ΔQ×1e3 = 3111.1（逐題見第 4.4 節）。

## 2. 交付表（逐項）

狀態：**完成**＝已實作並測試；**部分**＝已實作，部分驗證受阻；**受阻**＝缺資料或工具，未執行。

| 步驟 | 項目 | 狀態 | 修改／新增檔案 | 測試指令 | 結果 |
|---|---|---|---|---|---|
| 0 | 追蹤呼叫路徑、位序、去重、ABC、切分、計時 | 完成 | — | 讀碼 | 見第 1 節 |
| 0 | 原版基準（輸入 hash、候選、(L,A)、CEC、時間、指令） | 完成 | — | `screen_eval.py --configs off` | `data/screen_eval/*/inputs/*.json`、`runs/*__off.json` |
| 1 | cofactor、support、重排、常數、逐位運算、遮罩 | 完成 | `tools/tt.py` | `test_screen_solver.py` Step1Tables | 6 項通過，含 k<6 的短表 |
| 1 | `F0`、`F1`、`D` 同序 | 完成 | `tools/tt.py` `cofactors()` | 同上 | 逐列對照通過 |
| 1 | 候選記錄方法、切割變數、子函數來源、映射、根節點、成本；共用 builder；回溯可達 AND 與最大深度 | 完成 | `tools/screen_solver.py`（`Cand`、`Builder.cost`） | 同上 | 成本為從全部 PO 回溯的唯一 AND 數 |
| 1 | 逐列求值獨立參考；全 0／全 1、無關 PI、輸出順序、短表 | 完成 | `test_screen_solver.py` | 同上 | 通過 |
| 2 | Shannon／正單調／負單調；`Maj` 正反向、`x XOR a` | 完成 | `screen_solver.py` `recombine()` | Step2Unate | 相同子圖下 Shannon 3 AND、unate 2 AND |
| 3 | Shannon／正 Davio／負 Davio；D 結構判斷；XOR 成本計入 | 完成 | `recombine()`、`split()` | Step3Davio | `a OR b` / `a XOR b` 得 `D = a AND b`；D=0、1、非稀疏逐列一致 |
| 4 | 共用 `solve()`、變數排序、遞迴、上限、快取、循環防護 | 完成 | `Solver.solve/core/split/rank_vars` | Step4Recursion | 強制切 s 後在子表找到 {a,b,c} 可互換；整表沒有 |
| 5 | 輸出函數依賴 `Y = H(B)`、無環 | 完成 | `Solver.ofd/dependency` | Step5Dependency | `Y2 = and`、`Y3 = xor` 命中；反例拒絕 |
| 6 | DSD（AND／OR／XOR） | 完成 | `Solver.dsd*` | Step6Dsd | `(a⊕b)(c+d)` 命中；`ac+bd` 在 U=(a,b) 三種皆拒絕 |
| 7 | ACD（多輸出聯合、極性） | 完成 | `Solver.acd*` | Step7Acd | 8 張子表 3 類、2-bit 編碼還原正確 |
| 8 | 自對偶、固定遮罩、輸入輸出置換 | 完成 | `Solver.symmetry/pivot/comparator` | Step8Symmetry | Maj 自對偶、AND 非自對偶、輸出交換例子通過 |
| 9 | 近似對稱＋精確修正 | 完成 | `Solver.near` | Step9Near | 翻一個 bit 後精確檢查拒絕、修正後全列等價；修正過大回退 |
| 10 | 接回原流程：strash→CEC→&dc3→CEC，兩版本各自判定 | 完成 | `structure_screen.py`、`run_flow.py`、`run_area_round.py` | 端到端 `structural_starts`（ex275） | 失敗／逾時版本不進入 |
| 10 | 去重與支配沿用原規則 | 完成 | 未改 `structural_starts` 的規則 | 同上 | — |
| 10 | ≤3 輸入窮舉、固定 seed 多輸出、常數／反相／無關 PI、損壞候選、detector 命中 | 完成 | `test_screen_solver.py` | Step10Regression、Step10Abc、StepZCoverage | 278 個函數全通過；損壞候選被模擬與 ABC CEC 拒絕 |
| 10 | training 開發、validation 選設定、test 評估 | 部分 | `tools/screen_eval.py`、`tools/screen_v3_report.py` | 見第 4 節 | 篩選層級完成；搜尋層級受阻 |
| 10 | 2 workers、1800 秒 online search、相同總時間比較 | 受阻 | — | — | 缺 kNN pool 與 split（見第 6 節） |
| 10 | ΔQ 分段（screen／後續搜尋／總收益／淨增益） | 部分 | `screen_eval.py` | — | 只量到 screen 直接收益 |
| 交付 | 程式、測試、開關、重現指令 | 完成 | 見第 3、5 節 | — | — |
| 交付 | 每題命中、生成、CEC、加入、front、時間、最低 AND、ΔQ | 部分 | `screen_eval.py` 輸出 | — | 搜尋後的 front 與 ΔQ 受阻 |
| 交付 | 各方法改善／持平／退步彙整 | 完成（篩選層級） | `screen_v3_report.py` | — | 見第 4 節 |

## 3. 方法開關

`--screen-methods`（`run_flow.py`、`run_area_round.py`）或 `--methods`（`structure_screen.py`）：`none`（預設，原版篩選）、`all`，或逗號分隔：`shannon unate davio ofd dsd acd symmetry near legacy_sub`。`--screen-seconds` 為 v3 每題時間上限。其餘參數在 `screen_solver.Config`：每層切割變數數 `vars_per_level=2`、最大分解深度 `max_depth=2`、每個狀態保留候選 `keep=3`（另加最淺者）、`leaf_vars=3`、OFD 基底上限 3、DSD |U| 上限 3、ACD bound set 2–3、近似對稱候選 2、修正上限 12.5%、每題交給 ABC 的候選上限 12。

## 4. 評估結果（篩選層級短測，未接 Area search）

### 4.1 指標

- I：原始輸入；S：通過兩次判定之一（raw 或 `&dc3` 版本 CEC ok）、未與既有起點重複、且未被 I 支配的 screen 點；L0、A0 取自 I，各組固定。
- `ΔQ_screen = Q(I∪S) − Q(I)`（`lib.quality`，α = 1）。「output」計入較淺的點（以 L0 計），「archive」只計 L ≥ L0；本次三組兩者完全相同（沒有新增點比 L0 淺）。
- 淨增益：同一題「原版 screen + v3」減「原版 screen」的 ΔQ_screen。原版候選一定包含在新版中，加點不會讓 Q 下降，所以相對原版不會出現退步；表中的「退步」只會出現在 v3 設定之間的比較（時間上限造成）。
- 分數改善與 AND 減少分開列：「加權 AND 減少」= 每題 `100·(1 − e^(−淨 ΔQ))` 的平均（Q 是各深度 log 面積比的加權平均）；「最低 AND 減少」= 每題 `1 − minA_新/minA_原` 的平均。
- 所有數字都是 screen 層級短測：v3 每題 60 秒上限、4 個行程並行、Windows ABC `5c246cfb`。

### 4.2 Training（開發；9 題：ex265 ex255 ex260 ex270 ex256 ex211 ex213 ex206 ex295，proxy 輸入）

| 設定 | 改善／持平／退步（對原版） | ΔQ×1e3 合計 | 淨增益 | 加權 AND 減少 | 最低 AND 減少 | 平均 screen 秒 |
|---|---|---|---|---|---|---|
| off（原版） | — | 4231.4 | 0 | — | — | 2.7 |
| base（只有 v3 基礎建構） | 6／3／0 | 4402.3 | +170.8 | +1.85% | +0.50% | 3.4 |
| shannon | 8／1／0 | 4416.3 | +184.8 | +2.01% | +0.66% | 6.6 |
| shannon+unate | 8／1／0 | 4442.9 | +211.4 | +2.30% | +0.98% | 7.0 |
| shannon+davio | 8／1／0 | 4639.2 | +407.7 | +4.37% | +1.46% | 11.5 |
| shannon+ofd | 8／1／0 | 4416.3 | +184.8 | +2.01% | +0.66% | 7.1 |
| shannon+dsd | 8／1／0 | 4520.0 | +288.6 | +3.10% | +1.77% | 12.7 |
| shannon+acd | 8／1／0 | 4438.0 | +206.5 | +2.24% | +0.90% | 7.8 |
| shannon+symmetry | 8／1／0 | 4416.3 | +184.8 | +2.01% | +0.66% | 6.5 |
| shannon+near | 8／1／0 | 4416.3 | +184.8 | +2.01% | +0.66% | 20.8 |
| shannon+legacy_sub | 9／0／0 | 4423.8 | +192.4 | +2.09% | +0.66% | 7.0 |
| all | 7／2／0 | 4656.3 | +424.8 | +4.50% | +2.25% | 30.4 |

逐一加入時，相對「僅遞迴 Shannon」的邊際效果（ΔQ×1e3；額外 screen 秒數為每題平均）：

| 方法 | 改善／持平／退步 | 邊際淨增益 | 代表案例 | 額外秒數 |
|---|---|---|---|---|
| davio | 6／2／1 | +222.9 | ex265 +68.0、ex255 +48.4；ex295 −1.0 | 4.8 |
| dsd | 4／5／0 | +103.7 | ex265 +96.6 | 6.0 |
| unate | 1／8／0 | +26.6 | ex265 +26.6 | 0.4 |
| acd | 2／7／0 | +21.7 | ex265 +15.6、ex211 +6.1 | 1.1 |
| legacy_sub | 2／6／1 | +7.5 | ex255 +7.2；ex295 −0.2 | 0.3 |
| ofd | 0／9／0 | 0 | — | 0.5 |
| symmetry | 0／9／0 | 0 | — | 0 |
| near | 0／9／0 | 0 | — | 14.2 |

ex295 的兩個退步來自時間上限：14 輸入的狀態在 60 秒內沒有展開完，加入方法後切割分到的時間變少。

### 4.3 Validation（選設定；ex216 ex217 ex227 為已知 validation，另加 ex230 ex242 ex266 ex271 ex286，proxy 輸入）

| 設定 | 改善／持平／退步 | 淨增益 | 加權 AND 減少 | 最低 AND 減少 | 平均 screen 秒 |
|---|---|---|---|---|---|
| base | 4／4／0 | +309.6 | +3.58% | +1.50% | 5.4 |
| shannon+davio | 6／2／0 | +462.8 | +5.27% | +2.99% | 19.4 |
| shannon+unate+davio+dsd+acd | 5／3／0 | +482.4 | +5.51% | +3.23% | 42.3 |
| **shannon+unate+davio+dsd+acd+legacy_sub** | 5／3／0 | **+500.3** | +5.68% | +3.23% | 51.8 |
| all | 5／3／0 | +448.0 | +5.07% | +2.29% | 61.1 |

選定 `shannon,unate,davio,dsd,acd,legacy_sub`。代表案例：ex217 最低 AND 843 → 727（−13.8%，ΔQ×1e3 +103.0）；ex271 +278.8。`all` 較差，因為頂層把時間平分給沒有收益的 OFD、symmetry、near。

### 4.4 Test（評估；設定在看 test 之前固定；原始輸入為組員的 `out/*/pareto`）

原版 screen 是在這 15 題上開發的（`structure_screen.py` 註明），所以「off」本身已參考過 test；v3 的設定只用 training／validation 決定。

| 電路 | L0/A0 | 原版 ΔQ×1e3 | 新版 ΔQ×1e3 | 淨增益 | 加入（v3） | front 點（v3） | 最低 AND @L 原版 → 新版 | L≤L0 最佳 AND | screen 秒 原版/新版 | 編譯秒 原版/新版 | v3 命中／生成（主要方法） |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ex275 | 7/43 | 0.0 | 0.0 | +0.0 | 0 (0) | 0 (0) | 42@8 → 42@8 | 43 → 43 | 0.06/1.27 | 3.63/8.52 | davio 223/149, dsd 51/149, unate 330/103, acd 31/62, legacy_sub 56/352 |
| ex276 | 9/120 | 23.9 | 23.9 | +0.0 | 2 (0) | 2 (0) | 87@28 → 87@28 | 120 → 120 | 0.18/4.75 | 3.48/8.44 | davio 259/168, dsd 85/220, unate 474/74, acd 34/68, legacy_sub 92/556 |
| ex277 | 10/299 | 68.2 | 68.2 | +0.0 | 6 (0) | 2 (0) | 133@40 → 133@40 | 299 → 299 | 0.33/8.93 | 4.14/9.39 | davio 281/171, dsd 84/219, unate 570/68, acd 34/68, legacy_sub 95/609 |
| ex278 | 12/685 | 87.6 | 87.6 | +0.0 | 7 (1) | 2 (0) | 189@53 → 189@53 | 685 → 685 | 1.05/20.96 | 5.37/12.64 | davio 294/182, dsd 84/220, unate 658/69, acd 34/68, legacy_sub 106/610 |
| ex212 | 8/365 | 13.1 | 16.0 | +2.8 | 2 (1) | 2 (1) | 267@13 → 267@13 | 365 → 365 | 5.57/66.03 | 2.45/13.9 | davio 160/84, dsd 1648/3355, unate 748/68, acd 12/24, legacy_sub 884/2704 |
| ex262 | 13/2916 | 1111.3 | 1150.4 | +39.2 | 12 (8) | 3 (2) | 222@23 → 222@23 | 2916 → 2916 | 0.53/18.02 | 2.09/9.46 | davio 277/146, dsd 338/749, unate 280/35, acd 0/0, legacy_sub 191/1087 |
| ex281 | 13/2221 | 0.0 | 0.0 | +0.0 | 0 (0) | 0 (0) | 1009@26 → 1009@26 | 2221 → 2221 | 1.26/38.2 | 1.55/10.16 | davio 208/127, dsd 213/509, unate 468/54, acd 2/4, legacy_sub 253/1061 |
| ex282 | 15/2881 | 0.0 | 0.0 | +0.0 | 0 (0) | 0 (0) | 1130@27 → 1130@27 | 2881 → 2881 | 2.18/51.69 | 2.33/14.99 | davio 208/126, dsd 372/826, unate 476/48, acd 4/8, legacy_sub 367/1337 |
| ex246 | 12/795 | 0.0 | 0.0 | +0.0 | 0 (0) | 0 (0) | 747@14 → 747@14 | 795 → 795 | 3.78/66.06 | 5.08/23.56 | davio 112/60, dsd 519/1083, unate 224/41, acd 12/24, legacy_sub 345/1129 |
| ex200 | 14/5537 | 56.3 | 56.5 | +0.3 | 9 (5) | 1 (1) | 3504@16 → 3503@16 | 5537 → 5537 | 6.67/69.64 | 6.91/25.39 | davio 39/24, dsd 445/908, unate 42/10, acd 7/14, legacy_sub 257/579 |
| ex273 | 16/21546 | 691.5 | 698.4 | +6.9 | 9 (5) | 3 (1) | 643@49 → 643@49 | 21546 → 21546 | 3.62/68.45 | 5.96/29.87 | davio 169/93, dsd 375/804, unate 412/13, acd 0/0, legacy_sub 231/957 |
| ex293 | 15/16811 | 0.0 | 0.0 | +0.0 | 0 (0) | 0 (0) | 8173@24 → 8173@24 | 16811 → 16811 | 9.88/83.72 | 7.81/37.3 | davio 72/51, dsd 22/49, acd 0/0, legacy_sub 5/109 |
| ex252 | 15/2344 | 0.0 | 0.0 | +0.0 | 0 (0) | 0 (0) | 1992@32 → 1992@32 | 2344 → 2344 | 4.9/56.08 | 6.04/31.24 | davio 61/38, dsd 14/30, unate 48/33, acd 2/4, legacy_sub 2/6 |
| ex226 | 16/49425 | 161.1 | 167.2 | +6.1 | 9 (7) | 2 (1) | 28324@20 → 28092@23 | 49425 → 49425 | 9.8/82.03 | 9.96/58.89 | davio 92/58, dsd 538/1094, unate 144/8, acd 4/8, legacy_sub 274/744 |
| ex297 | 16/40401 | 898.1 | 898.1 | +0.0 | 30 (6) | 11 (0) | 7174@55 → 7174@55 | 40401 → 40401 | 16.65/74.85 | 60.8/90.63 | davio 74/56, acd 0/0, legacy_sub 0/70 |
| **合計** | | **3111.1** | **3166.4** | **+55.2** | | | | | 66.5/710.7 | 127.6/384.4 | |

「命中」＝ detector 條件成立的次數（各遞迴狀態合計），「生成」＝用到該方法的候選數。v3 每題平均多花 43 秒建構、17 秒編譯，約為一輪 1800 秒 Area 的 3.3%。

| 設定（test） | 改善／持平／退步 | 淨增益 | 加權 AND 減少 | 最低 AND 減少 | 平均 screen 秒 |
|---|---|---|---|---|---|
| 選定設定 | 5／10／0 | +55.2 | +0.36% | +0.06% | 47.4 |
| base（參考） | 3／12／0 | +22.5 | +0.15% | 0.00% | 5.7 |
| all（參考） | 3／12／0 | +48.9 | +0.32% | 0.00% | 61.7 |

### 4.5 方法歸因（test，選定設定，15 題合計）

| 方法 | 命中 | 生成（狀態內） | 送 ABC 候選 | CEC ok 版本 | 加入搜尋 | 最終 screen front 點 |
|---|---|---|---|---|---|---|
| shannon（遞迴切割） | —（永遠適用） | 1728 | 35 | 70 | 16 | 3 |
| davio | 2529 | 1533 | 30 | 60 | 15 | 3 |
| dsd | 4788 | 10215 | 27 | 54 | 13 | 2 |
| unate | 4874 | 624 | 19 | 38 | 9 | 2 |
| acd | 176 | 352 | 17 | 34 | 2 | 1 |
| legacy_sub | 3158 | 11910 | 14 | 28 | 9 | 1 |
| base（mux tree、ROM-3） | — | 18255 | 45 | 90 | 12 | 2 |

此表依「候選建構中任一處用到該方法」計數，一個候選可同時算進多個方法（頂層方法的計數在 `screen_v3_results/report.md`）。最終 front 點只指 screen 後的 `I ∪ S`，不是搜尋後的 front（受阻）。

### 4.6 彙整與建議

- **改善來自建構，不是搜尋**：本次只量 screen，所有收益都是建構本身。搜尋層級是否保留，尚未驗證。
- **值得預設啟用（搜尋層級確認後）**：`davio`（training 邊際收益最大；validation、test 的 front 點與 shannon、dsd 並列最多）、`dsd`、`shannon`（其他分解的遞迴框架）；`unate`、`acd`、`legacy_sub` 成本低、小幅正向，可一起開。
- **不建議預設**：`ofd`、`symmetry`、`near`。三者在 detector 測試中都會命中，但在 training 9 題的邊際收益都是 0；`near` 每題多花約 14 秒。保留為開關。
- **base 的份量**：只換基礎建構（多送幾個 ROM／mux tree 給 `&dc3`）就占 training 40%、validation 62%、test 41% 的淨增益。原版 screen 只把 ABC 前 (gates, depth) 最好的 grouped ROM 送去編譯，這是一個低成本的改進方向。
- **test 上沒有收益的反例（可重現）**：ex275、ex281、ex282、ex246、ex293、ex252 的所有 v3 點都被組員輸入支配；ex297 的旋轉 ROM 仍是最小。重現指令見第 5 節，`data/screen_eval/test/runs/<bench>__<設定>.json` 有每個候選的 (L,A) 與 CEC。回退路徑：不加 `--screen-methods`（預設），流程與原版相同。

## 5. 重現指令

Windows（本次使用的環境；路徑換成本機的可攜 Python 與 ABC）：

```powershell
$env:ABC = "<abc-env>\bin\abc.exe"
python area/area_v2/tools/test_screen_solver.py -v
python area/area_v2/tools/screen_eval.py --out area/area_v2/data/screen_eval/dev --bench ex265 ex255 ex260 ex270 ex256 ex211 ex213 ex206 ex295 --configs off base shannon shannon+unate shannon+davio shannon+ofd shannon+dsd shannon+acd shannon+symmetry shannon+near shannon+legacy_sub all --seconds 60 -j 4
python area/area_v2/tools/screen_eval.py --out area/area_v2/data/screen_eval/val --bench ex216 ex217 ex227 ex230 ex242 ex266 ex271 ex286 --configs off base shannon+davio shannon+unate+davio+dsd+acd shannon+unate+davio+dsd+acd+legacy_sub all --seconds 60 -j 4
python area/area_v2/tools/screen_eval.py --out area/area_v2/data/screen_eval/test --bench ex275 ex276 ex277 ex278 ex212 ex262 ex281 ex282 ex246 ex200 ex273 ex293 ex252 ex226 ex297 --configs off shannon+unate+davio+dsd+acd+legacy_sub base all --seconds 60 -j 4
python area/area_v2/tools/screen_v3_report.py dev=area/area_v2/data/screen_eval/dev val=area/area_v2/data/screen_eval/val test=area/area_v2/data/screen_eval/test > area/area_v2/screen_v3_results/report.md
```

`data/` 不在 git；三組的 `summary.csv`、`methods.csv`、`evaluation.json` 與 `report.md` 已複製到 `screen_v3_results/`（不含本機路徑）。`screen_eval.py` 會沿用已完成的 `runs/*.json`，中斷後重跑同一指令即可續跑。

WSL（團隊正式環境，含 Area 搜尋）：

```sh
# 基準組：既有 screen + 2b
python3 area/area_v2/tools/run_area_round.py prepare --bench ex297 --out runs/base_round
python3 area/area_v2/tools/run_area_round.py area --bench ex297 --out runs/base_round
# 新版：既有 screen + v3 + 2b（方法依第 4 節的建議設定）
python3 area/area_v2/tools/run_area_round.py prepare --bench ex297 --out runs/v3_round --screen-methods <設定>
python3 area/area_v2/tools/run_area_round.py area --bench ex297 --out runs/v3_round
```

## 6. 未驗證與受阻項目

| 項目 | 狀態 | 原因 | 解除方式 |
|---|---|---|---|
| Area online search（v2b，2 workers，1800 秒）的基準組與新版 | 受阻 | `online.py` 的 kNN pool（`data/redo/stages/S2.csv`、`S3.csv`、`snapshots.csv`）與 `data/pipeline/split.csv` 是本機資料，不在 git，也不在這台電腦；`run_area_round.py` 的 `--bench` 也需要 split | 在有資料的 WSL 執行第 5 節的 WSL 指令 |
| 後續搜尋收益 `Q(O) − Q(I∪S)`、總收益 `Q(O) − Q(I)`、搜尋後的新版淨增益 | 受阻 | 同上 | 同上；`area_round_report.py` 可算 Q |
| 相同總時間比較（screen 時間計入搜尋預算） | 受阻 | 同上 | 新版的 Area 時間設為 `1800 − screen 秒數` 再比較 |
| 搜尋後 archive 與含較淺結果的 output 分開統計 | 受阻 | 同上 | `online.py` 已分 `front.csv` 與 `shallower.csv` |
| WSL 與正式 ABC `ff1075f9` 的數值 | 未驗證 | 本機只有 Windows ABC `5c246cfb`；`&dc3` 的結果可能不同 | 在 WSL 重跑 `screen_eval.py`（`ABC=/opt/abc-ff1075f9/abc`） |
| test 的原始輸入 | 部分 | `area/data/github_in` 不在本機；改用 repo 內組員的 `out/*/pareto`，缺當時的 `delay_output_aig` | 有 `github_in` 時 `screen_eval.py` 會自動改用 |
| train／validation 的原始輸入 | 部分 | `data/pipeline/roots` 不在本機；改用 ABC 配方的 proxy 輸入，比組員的輸入弱，這兩組的收益會偏高 | 有 roots 時 `screen_eval.py` 會自動改用 |
| 資料切分 | 部分 | 只知道 15 題 test、12 題 train、3 題 validation；validation 另加 5 題角色未知（只可能是 train 或 validation）的題目 | 有 `split.csv` 時 `role()` 會自動讀取 |
| 時間上限下的重現性 | 注意 | v3 命中 60 秒上限時，結果隨機器速度改變；本次 4 個行程並行，i5-1335U（2 P-core + 8 E-core） | 要完全重現可改用 `max_states` 上限 |

尚未實測搜尋後效益，以下只是假設：篩選層級的新增點若在 L0 附近（`bestA_at_L0` 下降），v2b 的 root-depth share 會直接在較小的起點上壓面積，收益應大致保留；只在深處新增的點，收益取決於搜尋是否本來就能到達。
