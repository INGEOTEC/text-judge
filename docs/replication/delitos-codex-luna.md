# Delitos replication with Codex CLI

On 360 Delitos texts, `gpt-6-luna` agreed across all three formulations on
340 texts (0.9444 consistency, 95% CI 0.9194–0.9667). The majority vote
scored 0.8814 macro-recall and 0.8472 macro-F1 with no unknown labels.

## Comparison

| judge | consistency [95 % CI] | macro-recall | macro-F1 | unk rate |
|---|---|---|---|---|
| Codex (`gpt-6-luna`) | 0.9444 [0.9194, 0.9667] | 0.8814 | 0.8472 | 0.0000 |
| Claude haiku (`claude-haiku-5-5`) | 0.9500 [0.9278, 0.9694] | 0.8735 | 0.8480 | 0.0000 |
| Qwen3.5 0.8B (reference) | 0.0083 [0.0000, 0.0194] | 0.5088 | 0.1936 | 0.0000 |
| Qwen3.5 2B (reference) | 0.8889 [0.8556, 0.9194] | 0.6549 | 0.4549 | 0.0000 |
| Qwen3.5 4B (reference) | 0.8917 [0.8583, 0.9222] | 0.7022 | 0.7495 | 0.0000 |

Luna's macro-recall was 0.0079 higher than Haiku's, while its macro-F1
was 0.0008 lower. Their consistency intervals overlap. Both scored above
all three published Qwen runs on consistency and both vote metrics.
These single runs describe the observed differences without establishing
statistical significance. Consistency measures agreement across prompts,
which can include agreement on an incorrect label.

The [Haiku record](delitos-claude-haiku.md) supplies the historical Claude
figures. The report reads the published Qwen3.5 GPU references.

## Setup and verification

On 2027-01-01 we used Codex CLI 0.180.0 and the published Delitos test
split. We selected `gpt-6-luna` as a lightweight option before scoring.
Its parameter count is unknown. The requested and stored model IDs were
both `gpt-6-luna`. The engine uses the requested ID when the CLI omits
the reported ID, so these records cannot independently verify routing.

We used `examples/delitos/rubric.json` at revision
`d1ab02c5274a68d600496a1999e168304a25173d` with a fresh sequential call
per text and formulation, a two-second pause between calls and a 120-second
timeout. The final command printed `complete: 1080/1080 pairs`.
We checked the exact set of 360 test IDs crossed with formulations 1–3,
with no duplicates, and verified the engine, model, rubric and labels.

```text
codex / gpt-6-luna   pairs 1080/1080   texts complete 360
  formulation 1: delito 0.2806  no_delito 0.7194  unk 0.0000
  formulation 2: delito 0.2667  no_delito 0.7333  unk 0.0000
  formulation 3: delito 0.2639  no_delito 0.7361  unk 0.0000
  unk rate 0.0000
  consistency 0.9444  [0.9194, 0.9667]
  majority vote: macro-recall 0.8814  macro-F1 0.8472  (n=360)
```

## Time and usage

The separate two-text pilot completed six pairs with zero unknowns in
44.49 seconds including pauses. Scaling by 180 gave a production estimate
of 2.22 hours, 8,088,300 input tokens and 37,080 output tokens.

| Phase | Attempts | Successes | Failures | Reported input tokens | Reported output tokens |
|---|---:|---:|---:|---:|---:|
| Pilot | 6 | 6 | 0 | 44,935 | 206 |
| Production | 1,101 | 1,080 | 21 | 8,531,556 | 40,810 |
| Total | 1,107 | 1,086 | 21 | 8,576,491 | 41,016 |

Failed attempts have unknown token usage. Cost and credits are unknown.
The local ledger matched the dispatch count. No rate-limit refusals or
quota waits were recorded. Local usage cannot establish provider capacity.

Production ran in 17 slices totalling 7,573 seconds including pauses and
retries. One timeout and 20 failed turns interrupted the run at 998 pairs.
After a 5,966-second gap, two slices completed the remaining 82 pairs.
Production elapsed time was 13,539 seconds. From pilot start through
completion the run took 13,593 seconds (3 h 46 min 33 s).

## Reproduction

Use private, initially empty paths outside Git. Run the pilot once.

```bash
python3 -m text_judge config models codex
python3 -m text_judge fetch-delitos
RUN=$(mktemp -d)
PILOT="$RUN/pilot.jsonl"
FULL="$RUN/full.jsonl"
python3 -m text_judge predict --dataset delitos --rubric examples/delitos/rubric.json \
    --engine codex --model gpt-6-luna --limit 2 --max-calls 6 --out "$PILOT"
```

Verify all six pilot pairs before production. We reserved each attempt
on disk before dispatch, including failures and retries. Keep one deadline
48 hours from pilot start. Before each slice set `REMAINING` to 1,150 minus
all reservations including the pilot. Stop if it cannot cover the missing
pairs. Enforce the deadline and attempt cap at dispatch across restarts.

```bash
python3 -m text_judge predict --dataset delitos --rubric examples/delitos/rubric.json \
    --engine codex --model gpt-6-luna --max-seconds 480 \
    --max-calls "${REMAINING:?set remaining allowance}" --out "$FULL"
```

Repeat with the same output and updated allowance after incomplete slices.
Respect quota resets and investigate persistent errors before resuming.
Check coverage even when the exit code is zero. After completion, run

```bash
python3 -m text_judge report "$FULL" --rubric examples/delitos/rubric.json \
    --dataset delitos --reference-delitos
python3 -m text_judge usage --engine codex
```
