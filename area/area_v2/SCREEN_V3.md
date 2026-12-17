# Screen v3 工作交付表（IWLS 2026｜擴充 AIG Structure Screen）

分支 `area-screen-v3`（自 `area` 的 337d609 分出）。日期 2026-12-17。範圍：只分析 structure screen 本身（候選 AIG 的產生與量測）；不跑 v2b Area search。screen 與後面的 kNN 無關，不需要 training／validation／test 切分，主要結果直接用 15 題 test 電路與組員的實際輸入。

## 摘要

- **實作**：`tools/tt.py`（truth table 運算）與 `tools/screen_solver.py`（遞迴 `solve()`，9 個可開關方法），接到 `structure_screen.py`、`run_flow.py`、`run_area_round.py`。2026-12-18 起預設開啟 `shannon,davio`；`--screen-methods none` 時與 337d609 的原版篩選逐位元組相同。
- **測試**：`test_screen_solver.py` 37 項全部通過，包含 ≤3 輸入的 278 個單輸出函數窮舉、固定 seed 多輸出、ABC CEC 與損壞候選；每個 detector 都有實際命中。
- **正確性**：15 題 × 12 組 v3 設定共送出 853 個候選，raw 與 `&dc3` 兩個版本全部通過 CEC；送 ABC 前的全列模擬驗證失敗 0 次。
- **15 題的收益**（相對「組員輸入＋原版 screen」，ΔQ×1e3，Q 的 L0／A0 取自組員輸入）：

| 設定 | 有改善的題 | 淨 ΔQ×1e3 | 平均 screen 秒 |
|---|---|---|---|
| base（只有 v3 的 mux tree／ROM-3 基礎建構） | 3 | +22.5 | 5.7 |
| `shannon,davio`（單項最佳） | 4 | **+80.6** | 22.4 |
| 選定組合 `shannon,unate,davio,dsd,acd,legacy_sub` | 5 | +55.2 | 47.4 |
| `all` | 3 | +48.9 | 61.7 |
| 所有設定的點合併 | 5 | +104.1 | — |

- **A/L 變化**只出現在 5 題（ex212、ex262、ex273、ex226、ex200），其餘 10 題的 v3 點全被組員輸入或原版 screen 支配。最大的變化：ex273 在 L=20 由 10887 → 9477 AND（Davio），ex262 在 L=15 由 2042 → 1626、L=18 由 1607 → 1367，ex226 在 L=23 由 28324 → 28092（最小 AND −0.82%）。原版 screen 本身在這 15 題的收益是 +3111.1，v3 再加的部分相對很小。
- **各方法**：Davio 是唯一明顯有效的分解（超出 base +58.1）；ACD 只有 ex200 少 1 個 AND（+0.3）；unate、DSD、legacy_sub、OFD、symmetry、near 單獨加在 Shannon 上時，在這 15 題沒有任何超出 base 的收益。DSD 與 legacy_sub 只在和 Davio 一起用時，於 ex262 貢獻了 1367/18。
- **時間分配的問題**：選定組合與 `all` 反而比單開 Davio 少，原因是頂層把 60 秒平分給各方法，Davio 切割分到的時間變少，ex273 的 9477/20 沒找到。
- **已採用（2026-12-18）**：`shannon,davio` 設為預設（`screen_solver.DEFAULT_METHODS`）。要拿到合併後的 +104.1，可另外跑選定組合再合併，或改為先給 Davio 切割固定時間（後續改進）。

## 1. 環境與基準（Step 0）

| 項目 | 內容 |
|---|---|
| 呼叫路徑 | `benchmarks/truth/<bench>.truth` → `structure_screen.candidates()`（＋本次的 `extended_candidates()`）→ `compile_job()`：`read_blif; strash` → `&cec -t` 對 truth table → `&dc3` → 再 `&cec -t` → `run_flow.structural_starts()` 以 `lib.aig_hash` 去重、以原始輸入支配規則過濾 → `round1/inputs` |
| PI／PO 位序 | truth 檔每列一個 PO（第 0 列為 PO0）；最右字元為第 0 列；列索引 bit j 為 PI j。`tt.read_truth` 與原 `table()` 相同，BLIF 的 `n1..nN` 依序對應 PI0..PIn-1 |
| 常數與反相 | AIG literal = 2·node + 反相位元；0、1 為常數。所有 NOT 在 `tt.neg` 以 2^k 位元遮罩處理 |
| 去重與支配 | 沿用 `run_flow.structural_starts`：同一 AIG 本體（`aig_hash`）不重複；若有原始輸入 `L_in ≤ L` 且 `A_in ≤ A`，新候選不加入 |
| ABC | 本機為 Windows 版 ABC，commit `5c246cfb`（`abc.exe` SHA-256 `f476eb9c…`，取自 Codex 先前建立的 `abc-env`）。專案正式版本為 WSL 的 `ff1075f9`。所有比較用同一個執行檔，數值可能與 WSL 略有差異 |
| Python | CPython 3.13.17（可攜版，同上 `abc-env`）。本機沒有 WSL、系統 git 與系統 Python |
| 原始輸入 I | 15 題用組員的 `out/<類別>/<bench>/pareto/*.aig`（`area/data/github_in` 不在本機，缺當時的 `delay_output_aig`） |
| 計時 | `build_seconds`（候選建構）與 `compile_seconds`（ABC 編譯＋兩次 CEC）分開記錄；v3 每題時間上限 60 秒，頂層各方法平分剩餘時間 |
| 隨機性 | 沒有 seed。v3 在時間上限內是決定性的；命中時間上限時，結果會隨機器速度而變 |
| 原版重現 | 全部方法關閉時，`candidates()` 與 337d609 的 `structure_screen.py` 對 ex265、ex275、ex212、ex278、ex297、ex226 產生的候選（含 BLIF 全文）完全相同 |

基準記錄（原版 screen；候選格式為「種類 設定 raw A/L → &dc3 A/L，兩版 CEC，BLIF hash」；完整資料在 `data/screen_eval/test/inputs/*.json` 與 `runs/*__off.json`）：

| 電路 | truth SHA-256 | 輸入點 (L,A) | 原版候選 | 建構秒 | 編譯秒 |
|---|---|---|---|---|---|
| ex275（8 入 4 出） | 78de22a42a85 | (7,43)、(8,42) | grouped 68/10 → 46/8；count_rom 78/12 → 46/8；sqrt ×3（threshold 71/11 → 43/7），全部 ok/ok | 0.06 | 3.63 |
| ex297（14 入 14 出） | e781a8a1369d | 7 個，最淺 (16,40401) | 12 個：rotate 7813/58 → 7174/55、parallel 7953/39 → 7278/36、partial ×9、grouped，全部 ok/ok | 16.65 | 60.8 |

15 題的原版 screen 直接收益合計 ΔQ×1e3 = 3111.1（相對組員輸入）。

## 2. 交付表（逐項）

狀態：**完成**＝已實作並測試；**範圍外**＝使用者確認不需要。

| 步驟 | 項目 | 狀態 | 修改／新增檔案 | 測試指令 | 結果 |
|---|---|---|---|---|---|
| 0 | 追蹤呼叫路徑、位序、去重、ABC、計時 | 完成 | — | 讀碼 | 見第 1 節 |
| 0 | 原版基準（輸入 hash、候選、(L,A)、CEC、時間、指令） | 完成 | — | `screen_eval.py --configs off` | `data/screen_eval/test/inputs/*.json`、`runs/*__off.json` |
| 1 | cofactor、support、重排、常數、逐位運算、遮罩 | 完成 | `tools/tt.py` | `test_screen_solver.py` Step1Tables | 6 項通過，含 k<6 的短表 |
| 1 | `F0`、`F1`、`D` 同序 | 完成 | `tools/tt.py` `cofactors()` | 同上 | 逐列對照通過 |
| 1 | 候選記錄方法、切割變數、子函數來源、映射、根節點、成本；共用 builder；回溯可達 AND 與最大深度 | 完成 | `tools/screen_solver.py`（`Cand`、`Builder.cost`） | 同上 | 成本為從全部 PO 回溯的唯一 AND 數 |
| 1 | 逐列求值獨立參考；全 0／全 1、無關 PI、輸出順序、短表 | 完成 | `test_screen_solver.py` | 同上 | 通過 |
| 2 | Shannon／正單調／負單調；`Maj` 正反向、`x XOR a` | 完成 | `screen_solver.py` `recombine()` | Step2Unate | 相同子圖下 Shannon 3 AND、unate 2 AND |
| 3 | Shannon／正 Davio／負 Davio；D 結構判斷；XOR 成本計入 | 完成 | `recombine()`、`split()` | Step3Davio | `a OR b` / `a XOR b` 得 `D = a AND b`；D=0、1、非稀疏逐列一致 |
| 4 | 共用 `solve()`、變數排序、遞迴、上限、快取、循環防護 | 完成 | `Solver.solve/core/split/rank_vars` | Step4Recursion | 強制切 s 後在子表找到 {a,b,c} 可互換；整表沒有 |
| 5 | 輸出函數依賴 `Y = H(B)`、無環 | 完成 | `Solver.ofd/dependency` | Step5Dependency | `Y2 = and`、`Y3 = xor` 命中；反例拒絕 |
| 6 | DSD（AND／OR／XOR） | 完成 | `Solver.dsd*` | Step6Dsd | `(a⊕b)(c+d)` 命中；`ac+bd` 在 U=(a,b) 三種皆拒絕 |
| 7 | ACD（多輸出聯合、極性） | 完成 | `Solver.acd*` | Step7Acd | 8 張子表 3 類、2-bit 編碼還原正確；ACD 13/9 vs grouped ROM 15/6 |
| 8 | 自對偶、固定遮罩、輸入輸出置換 | 完成 | `Solver.symmetry/pivot/comparator` | Step8Symmetry | Maj 自對偶、AND 非自對偶、輸出交換例子通過 |
| 9 | 近似對稱＋精確修正 | 完成 | `Solver.near` | Step9Near | 翻一個 bit 後精確檢查拒絕、修正後全列等價；修正過大回退 |
| 10 | 接回原流程：strash→CEC→&dc3→CEC，兩版本各自判定 | 完成 | `structure_screen.py`、`run_flow.py`、`run_area_round.py` | 端到端 `structural_starts`（ex275） | 失敗／逾時版本不進入 |
| 10 | 去重與支配沿用原規則 | 完成 | 未改 `structural_starts` 的規則 | 同上 | — |
| 10 | ≤3 輸入窮舉、固定 seed 多輸出、常數／反相／無關 PI、損壞候選、detector 命中 | 完成 | `test_screen_solver.py` | Step10Regression、Step10Abc、StepZCoverage | 278 個函數全通過；損壞候選被模擬與 ABC CEC 拒絕 |
| 10 | 原版、僅遞迴 Shannon、逐一加入各判斷、全部啟用的比較 | 完成 | `tools/screen_eval.py`、`tools/screen_v3_changes.py` | 見第 5 節 | 第 4 節 |
| 10 | screen 直接收益 `Q(I∪S) − Q(I)` 與淨增益 | 完成 | `screen_eval.py` | — | 第 4 節 |
| 10 | v2b online search、後續搜尋收益、相同總時間比較 | 範圍外 | — | — | 只分析 structure screen |
| 交付 | 程式、測試、開關、重現指令 | 完成 | 第 3、5 節 | — | — |
| 交付 | 每題命中、生成、CEC、加入、front、時間、最低 AND、ΔQ、A/L 變化 | 完成 | `screen_v3_results/test/*`、`test_methods.md` | — | 第 4 節 |
| 交付 | 各方法改善／持平彙整與代表案例 | 完成 | `screen_v3_changes.py` | — | 第 4 節 |

## 3. 方法開關

`--screen-methods`（`run_flow.py`、`run_area_round.py`）或 `--methods`（`structure_screen.py`）：預設 `shannon,davio`（`screen_solver.DEFAULT_METHODS`），`none`（原版篩選）、`all`、`base`（只有 v3 基礎建構，供歸因），或逗號分隔：`shannon unate davio ofd dsd acd symmetry near legacy_sub`。`--screen-seconds` 為 v3 每題時間上限。其餘參數在 `screen_solver.Config`：每層切割變數數 `vars_per_level=2`、最大分解深度 `max_depth=2`、每個狀態保留候選 `keep=3`（另加最淺者）、`leaf_vars=3`、OFD 基底上限 3、DSD |U| 上限 3、ACD bound set 2–3、近似對稱候選 2、修正上限 12.5%、每題交給 ABC 的候選上限 12。

## 4. 15 題的各方法收益與 AIG A/L 變化

### 4.1 量法

- 每題、每組設定：原版 screen 加上 v3 候選，全部經 `strash → CEC → &dc3 → CEC`；raw 與 `&dc3` 兩個版本各自判定。
- 新點要加入，必須與既有起點不是同一個 AIG，且不被組員輸入支配（與 `run_flow.structural_starts` 相同）。
- 比較基準是「組員輸入＋原版 screen」。`淨 ΔQ = Q(I ∪ S_原版 ∪ S_v3) − Q(I ∪ S_原版)`，其中 Q 用 `lib.quality`（α = 1），L0、A0 取自組員輸入。
- 加點不會讓 Q 下降，所以相對原版不會退步。沒有任何新點比 L0 淺，所以 archive 與 output 兩種 Q 相同。
- 「`+X`」代表 `shannon,X`：在遞迴 Shannon 上逐一加入一個判斷；「selected」= `shannon,unate,davio,dsd,acd,legacy_sub`。
- v3 每題 60 秒上限、4 個行程並行。編譯秒數因不同設定共用已編譯的相同 BLIF，不能跨設定比較，表中只列建構秒數。

### 4.2 各設定總表

| 設定 | 有改善的題 | 淨 ΔQ×1e3 | 新進 front 的點數 | 最小 AND 下降（A/L） | 平均 screen 秒（含原版 4.4） |
|---|---|---|---|---|---|
| base | 3/15 | +22.5 | 3 | — | 5.7 |
| shannon | 3/15 | +22.5 | 3 | — | 11.9 |
| +unate | 3/15 | +22.5 | 3 | — | 12.2 |
| **+davio** | 4/15 | **+80.6** | 6 | ex226 28324/20 → 28095/23 | 22.4 |
| +dsd | 3/15 | +22.5 | 3 | — | 18.6 |
| +acd | 4/15 | +22.8 | 4 | ex200 3504/16 → 3503/16 | 13.0 |
| +legacy_sub | 3/15 | +22.5 | 3 | — | 12.9 |
| +ofd | 3/15 | +22.5 | 3 | — | 13.2 |
| +symmetry | 3/15 | +22.5 | 3 | — | 11.7 |
| +near | 3/15 | +22.5 | 3 | — | 25.5 |
| selected | 5/15 | +55.2 | 6 | ex200 → 3503/16；ex226 → 28092/23 | 47.4 |
| all | 3/15 | +48.9 | 4 | — | 61.7 |
| 所有設定合併 | 5/15 | +104.1 | — | ex200 → 3503/16；ex226 → 28092/23 | — |

### 4.3 每題淨 ΔQ×1e3（空白 = 0）

| 電路 | base | shannon | +unate | +davio | +dsd | +acd | +legacy_sub | +ofd | +symmetry | +near | selected | all |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ex212 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 |
| ex262 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +39.2 | +39.2 |
| ex200 |  |  |  |  |  | +0.3 |  |  |  |  | +0.3 |  |
| ex273 | +2.1 | +2.1 | +2.1 | +53.9 | +2.1 | +2.1 | +2.1 | +2.1 | +2.1 | +2.1 | +6.9 | +6.9 |
| ex226 |  |  |  | +6.2 |  |  |  |  |  |  | +6.1 |  |
| 其餘 10 題 |  |  |  |  |  |  |  |  |  |  |  |  |

### 4.4 有變化的 5 題：front 的 A/L 變化

格式 `A/L（原 A）`：新 AIG 的 AND 數／層數，括號內是加入前同深度（含更淺）的最佳 AND 數。

| 電路 | L0/A0 | 組員輸入 front（A/L） | 原版 screen 加入 | v3 新進 front | 產生的設定與建構 |
|---|---|---|---|---|---|
| ex212 | 8/365 | 365/8 … 296/11、271/15、268/16 | 267/13（grouped） | **282/12（原 296）** | 全部設定；v3 ROM-3 經 `&dc3`（423/15 → 282/12） |
| ex262 | 13/2916 | 2916/13、2883/14、2042/15 … 1481/21 | 222/23（product） | **1626/15（原 2042）** | 全部設定；v3 ROM-3（1792/16 → 1626/15） |
| | | | | **1367/18（原 1607）** | selected、all；Davio 切割 x0、F0 再切 x5，用到 dsd、legacy_sub（1492/21 → 1367/18） |
| ex273 | 16/21546 | 21546/16 … 11521/19、10887/20 … 10401/25 | 7702/42、643/49（product） | **10901/19（原 11521）** | base 與多數設定；v3 ROM-3（11861/19 → 10901/19） |
| | | | | **9477/20（原 10887）** | +davio；Davio 切割 x13，F0/F1 再切 x12、x10（10337/20 → 9477/20） |
| | | | | 10440/19（原 11521） | selected、all；Davio 切割 x10＋unate |
| ex226 | 16/49425 | 49425/16 … 36630/20 … 34100/27 | 28324/20（grouped） | **28146/22、28095/23（原 28324）** | +davio；頂層 Shannon 切 x14，子表 F0（切 x13）與 D 多數輸出用 Davio 重組（29928/24 → 28095/23） |
| | | | | **28092/23（原 28324）** | selected；同樣的切法，D 改用 dsd_peel（29924/24 → 28092/23） |
| ex200 | 14/5537 | 5537/14 … 3791/19、3674/21 | 3504/16（count_rom） | **3503/16（原 3504）** | +acd、selected；ACD bound set {x11,x12,x13}，μ=3（3704/19 → 3503/16） |

### 4.5 沒有變化的 10 題：v3 最好的 AIG 和現有 front 的差距

| 電路 | 現有 front 最小 A/L（來源） | v3 最小 AIG（A/L，設定） | 原因 |
|---|---|---|---|
| ex275 | 42/8（輸入） | 44/7（selected） | 輸入 43/7 支配 |
| ex276 | 87/28（原版 sqrt） | 113/12（全部） | 輸入 100/12 支配 |
| ex277 | 133/40（原版 sqrt） | 247/12（全部） | 與原版 grouped 247/12 相同 |
| ex278 | 189/53（原版 sqrt） | 507/15（全部） | 與原版 grouped 507/15 相同 |
| ex281 | 1009/26（輸入） | 2411/23（selected） | 輸入 1156/21 支配 |
| ex282 | 1130/27（輸入） | 2958/27（selected） | 輸入支配 |
| ex246 | 747/14（輸入） | 2199/25（+symmetry） | 輸入支配，差 3 倍 |
| ex293 | 8173/24（輸入） | 19696/20（shannon 等） | 輸入 8679/18 支配 |
| ex252 | 1992/32（輸入） | 10301/33（all） | 輸入支配，差 5 倍 |
| ex297 | 7174/55（原版 rotate） | 27243/19（全部） | 原版 grouped 27241/19 支配 |

完整的逐題、逐設定 A/L 列表在 [screen_v3_results/test_methods.md](screen_v3_results/test_methods.md)。

### 4.6 結論

- **收益來源只有兩種**：v3 的基礎建構（ROM-3／mux tree 全部送進 `&dc3`，原版只編譯 ABC 前 (gates, depth) 最好的那個），貢獻 +22.5；Davio 遞迴切割在 ex273、ex226、ex262 產生更小的中段點，單開時 +58.1（超出 base）。
- **在這 15 題沒有收益**：unate、DSD、legacy_sub、OFD、symmetry、near 單獨加入時都是 0；ACD 只有 ex200 少 1 個 AND。這些 detector 在單元測試都能命中，所以零收益是電路結構與時間預算造成，不是沒有執行。
- **組合反而變差**：頂層平分 60 秒，Davio 分到的時間變少。selected 與 all 都沒找到 ex273 的 9477/20。
- **10 題沒有變化**：組員輸入（多為 SOP／ABC 流程）比 v3 的遞迴分解小很多；例如 ex246、ex252，v3 最好的點也大 3–5 倍。
- **建議**：開 v3 時用 `shannon,davio`（每題約多 18 秒）。可考慮兩個後續改進：頂層先給 Davio 切割一段固定時間；原版 screen 也改為編譯多個 ROM 設定，而不只送 ABC 前最好的一個。

### 4.7 時間上限的影響

同樣 15 題、同樣 4 個行程的負載（兩個實驗各 2 個行程同時跑）。原始輸入與原版 screen 沿用第 4.2 節。

| 設定 | 時間上限 | 淨 ΔQ×1e3 | 平均 v3 建構秒 | 變化的 A/L |
|---|---|---|---|---|
| selected | 60 → 180 | +55.2 → +50.5 | 43 → 59 | ex273 的 10440/19 沒再出現，只剩 base 的 10901/19；ex226 多一點 28216/22 |
| all | 60 → 180 | +48.9 → +44.1 | 57 → 128 | ex273 同上 |
| shannon,davio（2 層、每層 2 變數） | 60 | +80.6 | 18 | 本來就在 60 秒內跑完，拉長時間結果相同 |
| shannon,davio（3 層、每層 3 變數） | 300 | +90.3 | 118 | ex273：9230/21（原 10752），但 9477/20 沒找到；ex226：28017/23、28204/22 |
| Davio 兩種深度合併 | — | +95.3 | — | — |
| 本次所有執行的點合併 | — | +118.8 | — | — |

- **時間拉長不一定變好**。`shannon`、`shannon,davio` 在 60 秒內就把 2 層搜尋跑完，多給時間不會變。selected 與 `all` 給到 180 秒反而下降：solver 依 ABC 前的 AND 數排序，每題只送 12 個候選給 ABC。搜得更多後換掉了一些候選，而 ABC 前較小的候選，在 `&dc3` 之後不一定較小。
- **放寬 Davio 的搜尋範圍有小幅收益**（+9.7），只出現在 ex273、ex226，代價是建構時間約 6.5 倍。
- **收益主要來自候選的多樣性**。不同設定的點合併後是 +118.8，高於任何單一設定。與其拉長單次時間，更有效的做法是：跑幾組不同設定再合併，或每題多送一些候選給 `&dc3`。

### 4.8 局部 rotation

原版 rotation 要求整張表每一列都滿足 `f(rot(x,s)) = rot(f(x),s)`（輸出以同樣步長旋轉，且輸入數 = 輸出數）；原版的 `partial` 只是少用幾個旋轉量，仍要求整表成立。`tools/rotation_probe.py` 檢查了幾種放寬：

| 放寬方式 | 15 題的結果 |
|---|---|
| 大多數列成立（近似 rotation） | 除 ex297（100%）外，最多 14%（ex226）；修正量太大 |
| 固定一個輸入後的子表有 rotation | 沒有任何一題完整成立（最多 2/16 個輸出） |
| 只旋轉一段連續輸入 | 只有 ex200 的 x11–x13 全部成立，那是三個可互換輸入，原版 `count_rom` 已用到（3504/16） |
| 輸入旋轉、輸出重新排列或不變 | ex252（8 個 2-bit 數字循環旋轉不變）、ex246 與 ex262（兩半交換不變，即交換律）；原版都抓不到 |

100 題中，原版只抓到 3 題嚴格 rotation（ex295、ex297、ex299）；放寬版另有 20 題，其中 18 題是兩半交換（group 2），group 4／8 只有 ex250–ex253。

ex252 的原型（`tools/probe_ex252_rotation.py`）：它還有一層部分對稱，8 個數字中只有 (i, i+4) 這 4 對可各自交換。先把每對排序，再對 4 對做 rotation 取代表，查表時只剩 2530／65536 列需要定義：

| 建構 | `&dc3` 後 A/L |
|---|---|
| v3 之前在 ex252 最好的點 | 10301/33 |
| 8 個數字循環旋轉取代表 + ROM（chunk 3） | 3823/50 |
| 4 對排序 + 4 對旋轉 + ROM（chunk 3） | 2771/44 |
| 同上，ROM 按 4-bit 單位分組（chunk 4） | **2423/41** |
| 組員輸入的 front | 2344/15、2275/16、2099/25、**1992/32** |

**從組員的 AIG 內部找**（`tools/aig_rotation_probe.py`，每題用組員面積最小的 AIG）：

- 先算每個 AND 節點的全域函數。對「全部輸入旋轉」和「連續 4 個以上輸入的區塊旋轉」兩種 σ，找出旋轉後仍對到 AIG 內節點的封閉軌道。
- 軌道長度 1 表示該節點在 σ 下不變；長度大於 1 表示幾個節點互為旋轉複本。
- 只計支撐 ≥ 5、且被 σ 動到的節點。MFFC 是重建這塊最多能拿掉的 AND 數。

| 電路 | 最大的 rotation 結構 | MFFC |
|---|---|---|
| ex297 | 輸出分成兩個長度 7 的旋轉軌道（整表 rotation） | 14350、13866 |
| ex200 | 在 x10–x13 旋轉下不變的內部節點（可互換輸入） | 283 |
| ex252 | 輸出在旋轉 2 位下不變；內部節點在旋轉 8 位下不變 | 輸出 440，內部 114 |
| ex262、ex246 | 輸出在兩半交換下不變；ex246 有內部節點 | 輸出 238、214，內部 42 |
| ex282、ex281 | 4 個輸入區塊旋轉下不變的節點 | 125（輸出）、47／35、23 |
| 其餘 8 題 | 4 輸入區塊的小節點 | ≤ 19 |

互為旋轉複本、長度大於 1 的內部軌道只有 ex273、ex297、ex277、ex226 的小節點，MFFC ≤ 15。替換一塊結構要先把輸入轉成代表值：k 個輸入、r 種旋轉約需 7·k·(r−1) 個 AND（16 輸入 8 種旋轉約 780），之後還要重建依賴全部輸入的函數。各大塊結構的對照：

- **ex297**：就是原版已利用的整表 rotation（7174/55 等點）。
- **ex200**：是 `count_rom`／ACD 已利用的可互換輸入（3504/16、3503/16）。
- **ex252、ex246、ex262**：是前面試過的整表不變性。

其餘結構的 MFFC 小於代表值的成本，所以組員 AIG 裡沒有可以只換「一部分」而省面積的 rotation 結構。

ex252 的 screen 點縮小約 4 倍，但仍被組員的 1992/32 支配，對 front 的收益是 0。ex246 的交換律已由 v3 `symmetry`（兩半交換）試過，最好 2199/25，對組員 747/14 也沒有收益；ex262 已由原版 `product` 範本處理（222/23）。所以局部或放寬的 rotation 在這 15 題沒有帶來新的 front 點，暫不做成正式方法。

## 5. 重現指令

Windows（本次使用的環境；路徑換成本機的可攜 Python 與 ABC）：

```powershell
$env:ABC = "<abc-env>\bin\abc.exe"
python area/area_v2/tools/test_screen_solver.py -v
python area/area_v2/tools/screen_eval.py --out area/area_v2/data/screen_eval/test --bench ex275 ex276 ex277 ex278 ex212 ex262 ex281 ex282 ex246 ex200 ex273 ex293 ex252 ex226 ex297 --configs off base shannon shannon+unate shannon+davio shannon+ofd shannon+dsd shannon+acd shannon+symmetry shannon+near shannon+legacy_sub shannon+unate+davio+dsd+acd+legacy_sub all --seconds 60 -j 4
python area/area_v2/tools/screen_v3_changes.py area/area_v2/data/screen_eval/test > area/area_v2/screen_v3_results/test_methods.md
```

WSL（團隊環境）：把 `python` 換成 `python3`，`ABC=/opt/abc-ff1075f9/abc`。流程中啟用 v3：

```sh
python3 area/area_v2/tools/run_area_round.py prepare --bench ex273 --out runs/v3_round --screen-methods shannon,davio
```

`data/` 不在 git；15 題的 `summary.csv`、`methods.csv`、`evaluation.json`、`test_methods.md` 已複製到 `screen_v3_results/`（不含本機路徑）。`screen_eval.py` 會沿用已完成的 `runs/*.json`，中斷後重跑同一指令即可續跑。

## 6. 注意事項

| 項目 | 說明 |
|---|---|
| ABC 版本 | 本機為 Windows ABC `5c246cfb`；正式的 `ff1075f9` 下 `&dc3` 結果可能不同，可在 WSL 重跑 `screen_eval.py` 確認 |
| 原始輸入 | 用 repo 內組員的 `out/*/pareto`；`area/data/github_in` 不在本機（缺當時的 `delay_output_aig`）。有該資料時 `screen_eval.py` 會自動改用 |
| 時間上限 | v3 命中 60 秒上限時，結果隨機器速度改變；本次 4 個行程並行，i5-1335U（2 P-core + 8 E-core）。要完全重現可改用 `max_states` 上限 |
| v2b 搜尋 | 不在本次範圍；screen 新增的點進入搜尋後的效果沒有量 |

## 附錄：其他電路（proxy 輸入）

開發時另在 17 題非 test 電路上跑過同樣的比較（ex265 ex255 ex260 ex270 ex256 ex211 ex213 ex206 ex295 ex216 ex217 ex227 ex230 ex242 ex266 ex271 ex286）。這些題沒有組員輸入，改用固定 ABC 配方產生的 proxy 輸入（`collapse`／`muxes`／`sop; fx` × `dc2`／`compress2rs`／`dc2; balance`／`resyn2`），比組員輸入弱，收益因此偏高：

| 題組 | 設定 | 淨 ΔQ×1e3（相對原版 screen） |
|---|---|---|
| 9 題 | base／shannon／+davio／+dsd／all | +170.8／+184.8／+407.7／+288.6／+424.8 |
| 8 題 | base／shannon+davio／selected／all | +309.6／+462.8／+500.3／+448.0 |

這 17 題上同樣是 Davio 收益最大；DSD、unate、ACD 有小幅正收益（主要在 ex265）；OFD、symmetry、near 為 0。結果在 `screen_v3_results/dev`、`screen_v3_results/val` 與 `report.md`。
