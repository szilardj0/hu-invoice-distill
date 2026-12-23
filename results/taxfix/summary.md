| run / set | n | correct | wrong (addresses crossed) | neutral | tax swaps before → after | Δ field accuracy [95% CI] |
|---|---|---|---|---|---|---|
| teacher_gptoss120b_v2/test | 500 | 0 | 0 (0) | 0 | 1 → 1 | +0.0000 [+0.0000, +0.0000] |
| teacher_gptoss120b_v2/test_handmade | 193 | 1 | 4 (4) | 0 | 27 → 30 | -0.0031 [-0.0073, +0.0005] |
| teacher_gptoss120b_v2/test_external2 | 195 | 6 | 2 (1) | 0 | 32 → 28 | +0.0026 [-0.0015, +0.0067] |
| qwen3.5-2b_v2_s20261215/test | 500 | 0 | 0 (0) | 0 | 0 → 0 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_v2_s20261215/test_handmade | 193 | 0 | 5 (3) | 0 | 23 → 28 | -0.0036 [-0.0073, -0.0010] |
| qwen3.5-2b_v2_s20261215/test_external2 | 195 | 14 | 0 (0) | 0 | 31 → 17 | +0.0115 [+0.0056, +0.0182] |
| qwen3.5-2b_v2_s20261216/test | 500 | 0 | 0 (0) | 0 | 0 → 0 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_v2_s20261216/test_handmade | 193 | 1 | 7 (4) | 0 | 23 → 29 | -0.0052 [-0.0104, -0.0010] |
| qwen3.5-2b_v2_s20261216/test_external2 | 195 | 18 | 1 (1) | 0 | 40 → 23 | +0.0138 [+0.0077, +0.0210] |
| qwen3.5-2b_v2_s20261217/test | 500 | 0 | 0 (0) | 0 | 1 → 1 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_v2_s20261217/test_handmade | 193 | 3 | 7 (6) | 0 | 22 → 26 | -0.0036 [-0.0093, +0.0021] |
| qwen3.5-2b_v2_s20261217/test_external2 | 195 | 14 | 4 (2) | 0 | 33 → 23 | +0.0072 [+0.0010, +0.0138] |
| qwen3.5-2b_s20261215_datefmt/test | 500 | 0 | 0 (0) | 0 | 3 → 3 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_s20261215_datefmt/test_handmade | 193 | 3 | 6 (4) | 0 | 23 → 26 | -0.0031 [-0.0073, +0.0010] |
| qwen3.5-2b_s20261215_datefmt/test_external2 | 195 | 11 | 2 (1) | 0 | 32 → 23 | +0.0059 [+0.0000, +0.0115] |
| qwen3.5-2b_s20261216_datefmt/test | 500 | 0 | 0 (0) | 0 | 1 → 1 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_s20261216_datefmt/test_handmade | 193 | 3 | 2 (2) | 0 | 23 → 22 | +0.0005 [-0.0026, +0.0041] |
| qwen3.5-2b_s20261216_datefmt/test_external2 | 195 | 6 | 1 (1) | 0 | 32 → 27 | +0.0036 [+0.0005, +0.0077] |
| qwen3.5-2b_s20261217_datefmt/test | 500 | 0 | 0 (0) | 0 | 0 → 0 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_s20261217_datefmt/test_handmade | 193 | 1 | 5 (5) | 0 | 21 → 25 | -0.0036 [-0.0078, +0.0000] |
| qwen3.5-2b_s20261217_datefmt/test_external2 | 195 | 13 | 2 (0) | 0 | 32 → 21 | +0.0069 [+0.0018, +0.0123] |

- **primary_set2_post_hoc**: shown (every v2 seed: field accuracy (taxfix - raw) 95% CI lower bound > 0)
- **control_test**: no regression (regression if any v2 seed's field-accuracy interval lies entirely below 0)
- **control_test_handmade**: regression (regression if any v2 seed's field-accuracy interval lies entirely below 0)
- student/teacher field accuracy, set 2, raw: 1.025 ± 0.004
- student/teacher field accuracy, set 2, both_repaired: 1.034 ± 0.003
- wrong repairs, all runs and sets: 48
- gold check data/val/val.jsonl: fired on gold 0/500; after crossing repaired 290/380, wrongly 0
- gold check data/v2/val/val_v2.jsonl: fired on gold 0/500; after crossing repaired 290/380, wrongly 0

_External set 2 is where the defect was found: its result is post-hoc, not a pre-registered test. Set 1 and the synthetic test are controls._

_Our records follow the NAV county rule by construction; on real invoices it holds for most companies but not all (e.g. after a seat move), so these gains are an upper bound._
