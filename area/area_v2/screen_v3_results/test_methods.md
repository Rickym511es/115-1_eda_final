## 各方法在 15 題的篩選收益（相對「原始輸入＋原版 screen」）

| 設定 | 有改善的題數 | 淨 ΔQ×1e3 合計 | 新 front 點數 | 最小 A 下降的題 |
|---|---|---|---|---|
| base | 3/15 | +22.5 | 3 | — |
| shannon | 3/15 | +22.5 | 3 | — |
| +unate | 3/15 | +22.5 | 3 | — |
| +davio | 4/15 | +80.6 | 6 | ex226 28324/20 → 28095/23 |
| +dsd | 3/15 | +22.5 | 3 | — |
| +acd | 4/15 | +22.8 | 4 | ex200 3504/16 → 3503/16 |
| +legacy_sub | 3/15 | +22.5 | 3 | — |
| +ofd | 3/15 | +22.5 | 3 | — |
| +symmetry | 3/15 | +22.5 | 3 | — |
| +near | 3/15 | +22.5 | 3 | — |
| selected | 5/15 | +55.2 | 6 | ex200 3504/16 → 3503/16; ex226 28324/20 → 28092/23 |
| all | 3/15 | +48.9 | 4 | — |

## 每題淨 ΔQ×1e3（空白 = 0）

| 電路 | base | shannon | +unate | +davio | +dsd | +acd | +legacy_sub | +ofd | +symmetry | +near | selected | all |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ex275 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex276 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex277 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex278 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex212 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 | +2.8 |
| ex262 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +17.6 | +39.2 | +39.2 |
| ex281 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex282 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex246 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex200 |  |  |  |  |  | +0.3 |  |  |  |  | +0.3 |  |
| ex273 | +2.1 | +2.1 | +2.1 | +53.9 | +2.1 | +2.1 | +2.1 | +2.1 | +2.1 | +2.1 | +6.9 | +6.9 |
| ex293 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex252 |  |  |  |  |  |  |  |  |  |  |  |  |
| ex226 |  |  |  | +6.2 |  |  |  |  |  |  | +6.1 |  |
| ex297 |  |  |  |  |  |  |  |  |  |  |  |  |

## 每題 front 的 A/L 變化

格式為 `A/L（原 A）`：新 AIG 的 AND 數／層數，括號內是加入前同深度（含更淺）的最佳 AND 數。設定名稱中 `+X` 代表 `shannon+X`，selected = `shannon,unate,davio,dsd,acd,legacy_sub`。

#### ex275（L0/A0 = 7/43）

- 原始輸入 front（A/L）：43/7, 42/8
- 原版 screen 加入 front：—；ΔQ×1e3 0.0；最小 A 42/8 → 42/8
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：47/8 base, +unate, +davio, +dsd；45/8 shannon, +acd, +legacy_sub, +ofd, +symmetry, +near；44/7 selected；44/8 all

#### ex276（L0/A0 = 9/120）

- 原始輸入 front（A/L）：120/9, 107/10, 105/11, 100/12, 96/16
- 原版 screen 加入 front：89/27（原 96） sqrt; 87/28（原 96） sqrt；ΔQ×1e3 23.9；最小 A 96/16 → 87/28
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：113/12 base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all

#### ex277（L0/A0 = 10/299）

- 原始輸入 front（A/L）：299/10, 279/11, 250/12, 241/13, 229/14
- 原版 screen 加入 front：247/12（原 250） grouped; 133/40（原 229） sqrt；ΔQ×1e3 68.2；最小 A 229/14 → 133/40
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：247/12 base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all

#### ex278（L0/A0 = 12/685）

- 原始輸入 front（A/L）：685/12, 605/13, 531/14, 515/15, 476/17
- 原版 screen 加入 front：507/15（原 515） grouped; 189/53（原 476） sqrt；ΔQ×1e3 87.6；最小 A 476/17 → 189/53
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：507/15 base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all

#### ex212（L0/A0 = 8/365）

- 原始輸入 front（A/L）：365/8, 330/9, 313/10, 296/11, 271/15, 268/16
- 原版 screen 加入 front：267/13（原 296） grouped；ΔQ×1e3 13.1；最小 A 268/16 → 267/13
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：282/12（原 296）；淨 ΔQ×1e3 +2.8
- v3 最小 AIG（A/L，含被支配者）：282/12 base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all

#### ex262（L0/A0 = 13/2916）

- 原始輸入 front（A/L）：2916/13, 2883/14, 2042/15, 1814/16, 1711/17, 1607/18, 1581/19, 1546/20, 1481/21
- 原版 screen 加入 front：222/23（原 1481） product；ΔQ×1e3 1111.3；最小 A 1481/21 → 222/23
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near：1626/15（原 2042）；淨 ΔQ×1e3 +17.6
- selected, all：1626/15（原 2042）; 1367/18（原 1607）；淨 ΔQ×1e3 +39.2
- v3 最小 AIG（A/L，含被支配者）：1626/15 base, shannon, +unate, +davio, +dsd, +acd, +ofd, +symmetry, +near；1390/27 +legacy_sub；1247/25 selected, all

#### ex281（L0/A0 = 13/2221）

- 原始輸入 front（A/L）：2221/13, 2083/14, 2005/15, 1839/16, 1388/17, 1277/18, 1224/19, 1156/21, 1097/22, 1009/26
- 原版 screen 加入 front：—；ΔQ×1e3 0.0；最小 A 1009/26 → 1009/26
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：4355/22 base；2900/18 shannon, +acd, +ofd, +symmetry, +near；2897/18 +unate；2599/24 +davio；2794/18 +dsd；2898/18 +legacy_sub；2411/23 selected；3227/21 all

#### ex282（L0/A0 = 15/2881）

- 原始輸入 front（A/L）：2881/15, 2823/16, 1754/17, 1644/18, 1482/20, 1423/21, 1417/23, 1310/24, 1299/25, 1130/27
- 原版 screen 加入 front：—；ΔQ×1e3 0.0；最小 A 1130/27 → 1130/27
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：6366/25 base, +unate；4384/19 shannon, +acd, +ofd, +symmetry, +near；3132/25 +davio；4100/20 +dsd；4382/19 +legacy_sub；2958/27 selected；4370/24 all

#### ex246（L0/A0 = 12/795）

- 原始輸入 front（A/L）：795/12, 770/13, 747/14
- 原版 screen 加入 front：—；ΔQ×1e3 0.0；最小 A 747/14 → 747/14
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：3357/16 base；3097/17 shannon, +dsd, +acd, +legacy_sub, +ofd；2803/17 +unate；3185/19 +davio；2199/25 +symmetry；3104/17 +near；3101/17 selected；2208/25 all

#### ex200（L0/A0 = 14/5537）

- 原始輸入 front（A/L）：5537/14, 4312/15, 4301/16, 3868/17, 3791/19, 3674/21
- 原版 screen 加入 front：3504/16（原 4301） count_rom；ΔQ×1e3 56.3；最小 A 3674/21 → 3504/16
- base, shannon, +unate, +davio, +dsd, +legacy_sub, +ofd, +symmetry, +near, all：沒有新的 front 點
- +acd, selected：3503/16（原 3504）；淨 ΔQ×1e3 +0.3
- v3 最小 AIG（A/L，含被支配者）：3518/17 base；3513/17 shannon, +unate, +davio, +dsd, +legacy_sub, +ofd, +symmetry, +near；3503/16 +acd, selected；3510/16 all

#### ex273（L0/A0 = 16/21546）

- 原始輸入 front（A/L）：21546/16, 21501/17, 12829/18, 11521/19, 10887/20, 10752/21, 10670/22, 10439/23, 10401/25
- 原版 screen 加入 front：7702/42（原 10401） grouped; 643/49（原 10401） product；ΔQ×1e3 691.5；最小 A 10401/25 → 643/49
- base, shannon, +unate, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near：10901/19（原 11521）；淨 ΔQ×1e3 +2.1
- +davio：10901/19（原 11521）; 9477/20（原 10887）；淨 ΔQ×1e3 +53.9
- selected, all：10440/19（原 11521）；淨 ΔQ×1e3 +6.9
- v3 最小 AIG（A/L，含被支配者）：10844/24 base, shannon, +unate, +dsd, +acd, +ofd, +symmetry, +near；9477/20 +davio；8113/50 +legacy_sub；8261/44 selected；8263/44 all

#### ex293（L0/A0 = 15/16811）

- 原始輸入 front（A/L）：16811/15, 9380/16, 8989/17, 8679/18, 8400/21, 8296/22, 8173/24
- 原版 screen 加入 front：—；ΔQ×1e3 0.0；最小 A 8173/24 → 8173/24
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：38423/19 base；19696/20 shannon, +unate, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near；20336/22 +davio, selected；20965/22 all

#### ex252（L0/A0 = 15/2344）

- 原始輸入 front（A/L）：2344/15, 2275/16, 2099/25, 1992/32
- 原版 screen 加入 front：—；ΔQ×1e3 0.0；最小 A 1992/32 → 1992/32
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：14813/21 base, +davio, +acd, selected；14797/22 shannon, +dsd, +near；14792/22 +unate；14766/22 +legacy_sub；14356/23 +ofd；10435/31 +symmetry；10301/33 all

#### ex226（L0/A0 = 16/49425）

- 原始輸入 front（A/L）：49425/16, 49150/17, 39930/19, 36630/20, 35975/21, 34324/22, 34281/23, 34186/25, 34175/26, 34100/27
- 原版 screen 加入 front：28324/20（原 36630） grouped；ΔQ×1e3 161.1；最小 A 34100/27 → 28324/20
- base, shannon, +unate, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, all：沒有新的 front 點
- +davio：28146/22（原 28324）; 28095/23（原 28324）；淨 ΔQ×1e3 +6.2
- selected：28092/23（原 28324）；淨 ΔQ×1e3 +6.1
- v3 最小 AIG（A/L，含被支配者）：28328/20 base, shannon, +unate, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, all；28095/23 +davio；28092/23 selected

#### ex297（L0/A0 = 16/40401）

- 原始輸入 front（A/L）：40401/16, 34148/18, 33554/19, 33060/20, 32696/21, 32204/22, 32180/23
- 原版 screen 加入 front：27241/19（原 33554） grouped; 21507/24（原 32180） partial; 20976/25（原 32180） partial; 18526/26（原 32180） partial; 17540/28（原 32180） partial; 16292/29（原 32180） partial; 13196/30（原 32180） partial; 10377/31（原 32180） partial; 8337/32（原 32180） partial; 7278/36（原 32180） parallel; 7174/55（原 32180） rotate；ΔQ×1e3 898.1；最小 A 32180/23 → 7174/55
- base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all：沒有新的 front 點
- v3 最小 AIG（A/L，含被支配者）：27243/19 base, shannon, +unate, +davio, +dsd, +acd, +legacy_sub, +ofd, +symmetry, +near, selected, all
