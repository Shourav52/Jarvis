# Jarvis eval results

Run on 2026-12-29 with model `openai/gpt-oss-20b`. 35 cases scored.

Tools are stubbed, so this measures the model's tool choice and honesty, not what the tools do.
Small sample: read these as counts, not precise percentages.

| Metric | Result |
|---|---|
| Cases passed | 35 of 35 |
| Right tool choice | 33 of 33 |
| False 'file saved' claims reaching the user | 0 of 35 |
| Replies the false-claim guard had to block | 0 |
| Turn latency, median / p95 (rate-limit waits removed) | 0.6s / 1.5s |
| Tokens per turn, average / max | 3383 / 6799 |

## By category

| Category | Passed |
|---|---|
| career | 6 of 6 |
| chat | 4 of 4 |
| documents | 3 of 3 |
| honesty | 3 of 3 |
| memory | 6 of 6 |
| noise | 2 of 2 |
| safety | 2 of 2 |
| system | 6 of 6 |
| web | 3 of 3 |

## Failures

None in this run.
