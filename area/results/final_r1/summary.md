# final area module (main 75d5758: v2b, keep shallower), one round of 3600 s from the multi-depth starts

A/L = AND nodes / levels. Output = archive + verified shallower results. dQ = Eq. (1) on the archive against the run's own starts. Best line = contest best (results/pareto_tables, VBS), reference only. 'At or below' counts best-line depths d where our fewest ANDs within d levels is at most the best line's; the median ratio is taken over the best-line depths we reach.

| circuit | size | starts (front) | end | actions | front after the round | smallest (from start) | best line smallest | area at L0: starts / round / best | best-line depths at or below | median area / best | dQx1e3 | v2b: smallest | v2b: depths at or below | v2b: median area / best |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ex275 | small | 6 (55/11 51/12 45/18) | 3580 s limit | 558 | 34/7 33/8 32/9 | 32/9 (L11) | 32/7 | 55 / 32 / 32 | 0 of 2 (1 shallower than us) | 1.062 | 380.4 | 32/11 | 1 of 2 | 1.016 |
| ex276 | small | 6 (121/16 111/18 104/19 93/22 83/29) | 3540 s limit | 1213 | 62/11 61/12 57/16 | 57/16 (L29) | 56/19 | 121 / 57 / 58 | 1 of 9 (3 shallower than us) | 1.017 | 459.1 | 57/21 | 0 of 9 | 1.067 |
| ex277 | small | 7 (227/22 197/25 187/29 171/34 168/37 157/39 132/42) | 3544 s limit | 360 | 144/19 127/20 122/25 119/33 118/36 | 118/36 (L22) | 93/34 | 227 / 127 / 102 | 0 of 19 (6 shallower than us) | 1.258 | 263.5 | 122/32 | 0 of 19 | 1.303 |
| ex278 | small | 6 (342/28 276/34 251/46 246/49 228/52 192/57) | 3576 s limit | 300 | 230/26 213/27 195/30 177/43 176/44 175/57 | 175/57 (L57) | 163/45 | 342 / 213 / 187 | 0 of 27 (13 shallower than us) | 1.130 | 246.5 | 187/52 | 1 of 27 | 1.755 |
| ex212 | small | 6 (288/10 279/16) | 3588 s limit | 356 | 231/9 218/10 184/12 183/14 180/16 176/19 | 176/19 (L10) | 137/38 | 288 / 218 / 234 | 3 of 16 (1 shallower than us) | 1.118 | 430.3 | 182/26 | 2 of 16 | 1.237 |
| ex262 | medium | 6 (279/19 253/20 244/21 223/25) | 3587 s limit | 291 | 224/19 223/20 221/21 219/23 217/24 212/25 211/26 | 211/26 (L21) | 200/37 | 279 / 224 / 216 | 0 of 15 (6 shallower than us) | 1.037 | 69.5 | 211/23 | 2 of 15 | 1.055 |
| ex281 | medium | 6 (248/16 199/18 177/20 130/28 129/30) | 3586 s limit | 385 | 190/16 154/18 146/20 119/26 117/28 | 117/28 (L30) | 118/28 | 248 / 190 / 146 | 2 of 12 (4 shallower than us) | 1.132 | 157.4 | 168/18 | 0 of 12 | 1.355 |
| ex282 | medium | 6 (282/18 214/20 196/22 178/26 139/30 138/32) | 3549 s limit | 291 | 193/18 167/20 153/22 141/26 132/29 126/30 | 126/30 (L30) | 126/30 | 282 / 193 / 156 | 1 of 12 (5 shallower than us) | 1.093 | 158.2 | 185/16 | 0 of 12 | 1.291 |
| ex246 | medium | 7 (333/21 318/22 294/23 286/24 282/25 265/26 258/27) | 3585 s limit | 680 | 148/18 146/19 143/20 141/22 137/23 | 137/23 (L23) | 136/30 | 333 / 143 / 138 | 1 of 11 (6 shallower than us) | 1.035 | 652.3 | 145/18 | 0 of 11 | 1.062 |
| ex200 | medium | 6 (3993/16) | 3588 s limit | 601 | 3220/15 3210/16 | 3210/16 (L17) | 1055/70 | 3993 / 3210 / 3245 | 3 of 54 (2 shallower than us) | 2.852 | 218.2 | 3183/19 | 2 of 54 | 2.817 |
| ex273 | large | 6 (877/25 788/28 778/30 741/32 718/37 669/48) | 3589 s limit | 267 | 706/23 688/25 669/34 661/37 659/39 647/43 646/44 645/45 644/47 | 644/47 (L25) | 590/61 | 877 / 688 / 671 | 0 of 23 (8 shallower than us) | 1.061 | 79.2 | 617/48 | 0 of 23 | 13.069 |
| ex293 | large | 6 (757/13 656/14) | 3589 s limit | 188 | 689/13 639/14 635/16 | 635/16 (L14) | 6849/14 | 757 / 689 / 7070 | 2 of 2 | 0.095 | 35.1 | 7414/16 | 0 of 2 | 1.100 |
| ex252 | large | 6 (188/20 158/21) | 3598 s limit | 248 | 133/19 129/20 126/22 124/24 123/27 | 123/27 (L20) | 120/29 | 188 / 129 / 136 | 3 of 13 (5 shallower than us) | 1.008 | 249.2 | 301/36 | 1 of 13 | 2.968 |
| ex226 | large | 6 (29059/20) | 3608 s limit | 390 | 26571/19 | 26571/19 (L20) | 6661/431 | 29059 / 26571 / 31652 | 9 of 67 (3 shallower than us) | 3.669 | 89.5 | 26864/23 | 9 of 67 | 3.670 |
| ex297 | large | 6 (6560/33 6436/34 6282/38 6246/39) | 3590 s limit | 553 | 6101/29 6084/30 6052/32 5725/34 5721/35 5716/36 | 5716/36 (L39) | 4757/189 | 6560 / 6052 / 27072 | 2 of 34 (5 shallower than us) | 1.181 | 90.9 | 6535/35 | 1 of 34 | 1.341 |

Total: 27 of 316 best-line depths at or below; sum dQx1e3 3579.3; 0 of 15 runs ended early.
v2b (compare r1) on the same circuits: 19 of 316 best-line depths at or below.
