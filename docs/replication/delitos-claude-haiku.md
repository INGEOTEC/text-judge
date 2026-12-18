# Delitos replication with Claude Code (haiku)

The Delitos test set (360 texts) labelled with the three formulations of
`examples/delitos/rubric.json`, one text and one formulation per call, using
the small model of Claude Code. The same procedure ran on a GPU with Qwen3.5
0.8B, 2B and 4B; their published labels are the reference.

This document holds aggregate numbers only: no text, no response and no
per-item labels.

## Setup

- Date: 2026-12-18.
- Engine and model: `claude`, `haiku`. The model id the host reported:
  `claude-haiku-5-5`.
- Claude Code: 2.1.347.
- The run is complete: 1080/1080 pairs (360 texts x 3 formulations), no
  failed call, no rate limit.
- The run was made in slices of 480 s. The same command was repeated until it
  printed `complete: 1080/1080 pairs`:

```bash
python3 -m text_judge predict --dataset delitos --rubric examples/delitos/rubric.json \
    --engine claude --model haiku --max-seconds 480 \
    --out "$TEXT_JUDGE_CACHE/runs/delitos-test-claude-haiku.jsonl"
```

A 6-call smoke slice (`--limit 2`) ran first and showed no `unk`.

## Report

```bash
python3 -m text_judge report "$TEXT_JUDGE_CACHE/runs/delitos-test-claude-haiku.jsonl" \
    --rubric examples/delitos/rubric.json --dataset delitos --reference-delitos
```

```
claude / claude-haiku-5-5   pairs 1080/1080   texts complete 360
  formulation 1: delito 0.2583  no_delito 0.7417  unk 0.0000
  formulation 2: delito 0.2611  no_delito 0.7389  unk 0.0000
  formulation 3: delito 0.2444  no_delito 0.7556  unk 0.0000
  unk rate 0.0000
  consistency 0.9500  [0.9278, 0.9694]
  majority vote: macro-recall 0.8735  macro-F1 0.8480  (n=360)

reference (Qwen3.5, GPU, published)

reference / qwen3.5-0.8b   pairs 1080/1080   texts complete 360
  formulation 1: delito 0.0083  no_delito 0.9917  unk 0.0000
  formulation 2: delito 0.9861  no_delito 0.0139  unk 0.0000
  formulation 3: delito 1.0000  no_delito 0.0000  unk 0.0000
  unk rate 0.0000
  consistency 0.0083  [0.0000, 0.0194]
  majority vote: macro-recall 0.5088  macro-F1 0.1936  (n=360)

reference / qwen3.5-2b   pairs 1080/1080   texts complete 360
  formulation 1: delito 0.6667  no_delito 0.3333  unk 0.0000
  formulation 2: delito 0.7639  no_delito 0.2361  unk 0.0000
  formulation 3: delito 0.7694  no_delito 0.2306  unk 0.0000
  unk rate 0.0000
  consistency 0.8889  [0.8556, 0.9194]
  majority vote: macro-recall 0.6549  macro-F1 0.4549  (n=360)

reference / qwen3.5-4b   pairs 1080/1080   texts complete 360
  formulation 1: delito 0.0889  no_delito 0.9111  unk 0.0000
  formulation 2: delito 0.0417  no_delito 0.9583  unk 0.0000
  formulation 3: delito 0.1500  no_delito 0.8500  unk 0.0000
  unk rate 0.0000
  consistency 0.8917  [0.8583, 0.9222]
  majority vote: macro-recall 0.7022  macro-F1 0.7495  (n=360)
```

## Comparison

| judge | consistency [95 % CI] | macro-recall | macro-F1 | unk rate |
|---|---|---|---|---|
| Claude haiku (`claude-haiku-5-5`) | 0.9500 [0.9278, 0.9694] | 0.8735 | 0.8480 | 0.0000 |
| Qwen3.5 0.8B (reference) | 0.0083 [0.0000, 0.0194] | 0.5088 | 0.1936 | 0.0000 |
| Qwen3.5 2B (reference) | 0.8889 [0.8556, 0.9194] | 0.6549 | 0.4549 | 0.0000 |
| Qwen3.5 4B (reference) | 0.8917 [0.8583, 0.9222] | 0.7022 | 0.7495 | 0.0000 |

The vote scores are macro-recall and macro-F1 of the majority vote against the
gold labels (n=360; 76 `delito`, 284 `no_delito`). Consistency is stability,
not accuracy.

## Observations

- Claude haiku's consistency (0.9500) is above qwen3.5-4b's 0.8917, and the
  two 95 % intervals do not overlap (0.9278 to 0.9694 against 0.8583 to 0.9222).
- Its majority vote has the highest macro-recall (0.8735) and macro-F1
  (0.8480) of the four judges. These are single runs with no statistical test
  between judges, so the differences are descriptive.
- The label proportions barely move between formulations for haiku (`delito`
  0.2583, 0.2611 and 0.2444), unlike qwen3.5-0.8b, which almost always answers
  `no_delito` with formulation 1 and `delito` with formulations 2 and 3.
- No answer was `unk`: every reply was parsed.
- Haiku labels about a quarter of the texts as `delito`, against 76 of 360
  (21 %) in the gold labels.

## Consumption

```bash
python3 -m text_judge usage --engine claude
```

```
ledger: /home/mgraffg/.local/state/text-judge/usage.jsonl

last 5 hours:
  engine  model             calls    ok  failed  in tokens  out tokens  cost USD  credits
  claude  claude-haiku-5-5   1176  1176       0     962590      350882    0.3672        -

today (local day):
  engine  model             calls    ok  failed  in tokens  out tokens  cost USD  credits
  claude  claude-haiku-5-5   1176  1176       0     962590      350882    0.3672        -

last 7 days:
  engine  model             calls    ok  failed  in tokens  out tokens  cost USD  credits
  claude  claude-haiku-5-5   1176  1176       0     962590      350882    0.3672        -

all time:
  engine  model             calls    ok  failed  in tokens  out tokens  cost USD  credits
  claude  claude-haiku-5-5   1176  1176       0     962590      350882    0.3672        -

note: these figures count only text-judge's own calls on this machine; other sessions of the same host (interactive work, other tools, other machines) spend from the same account and are not counted, so the real consumption is higher.
```

These are text-judge's own calls only: other sessions of the same account also
consumed, so the real consumption is higher.

The ledger shows 1,176 calls, not 1,086 (6 smoke + 1,080). The extra 90 are
real calls: during the run two slices were started at the same time by mistake
and judged the same 90 pairs twice. Nothing was corrupted: the results file
has 1,170 lines, all valid, and `report` keeps the last label of a repeated
pair. In 3 of those 90 pairs the second call gave a different label than the
first.
