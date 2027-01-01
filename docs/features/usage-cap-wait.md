---
id: usage-cap-wait
name: Waiting for the usage cap and the network
promise: A run that hits the account's usage limit or loses the network waits and resumes the same item instead of ending.
pain: The account allows a quota of use per 5-hour window. A run that meets the limit at 1 a.m. stops, and the hours left until morning are wasted.
group: unattended run
state: partial
evidence: None for the 30 days, since no wait happened. Known instead, in the records still on disk from before 2026-11-30, 4 waits in 3 WeGo runs, and 6 runs that ended on the limit and used 24.6 of the 45.4 hours they asked for (24.6 / 45.4 = 54%)
evidence_source: pausa_de_cota and run_end events in .claude/queues/*/until/*.jsonl under ~/coding/wego, and docs/estrategia-loops-longos.md, section 2
use_30d: 0 waits in 49 finished WeGo runs and 0 in 36 cepa runs. One switch to the fallback model and one item session cut by the limit, both in WeGo. The usage reading that feeds the forecast was empty in all 541 item records of December (WeGo and cepa together)
use_source: run_end (esperas_de_cota), limite_de_modelo and item_end (cota_5h, motivo_fim) events in .claude/queues/*/until/*.jsonl under ~/coding, repositories wego-* and cepa
measure:
  use: {source: runs, event: [pausa_de_cota, limite_de_uso, limite_de_modelo, queda_de_rede]}
  benefit: {not_measured: "what a wait saved is not recorded"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a line in the terminal saying the run sleeps until the reset time, and the rows "5h quota waits" and "network drops" in the report at the end
pieces:
  - common/bin/cepa-run
  - docs/cepa-until.md (section "The account's 5-hour usage cap")
  - docs/proof/cepa-until-cota.yaml
harness_needs: [read the usage reading and the reset time from a session's output, tell a usage refusal from a network error, start a session on a named model]
next_version: keep
next_version_note: Gap 13 of the Pi migration. A Claude model in Pi exposes weekly usage, and for a ChatGPT login the run must recognise the refusal and wait.
---
## How it works

1. Each item runs in its own agent session, and the supervisor reads that session's output. When the output says the account's limit was hit and names the reset time, the supervisor sleeps until then and starts the same item again. That attempt does not count as a failure of the item.
2. Before each item it forecasts usage: the last reading plus the most expensive item measured in this window. If the next item would not fit, it waits before starting instead of being cut halfway.
3. When only one model's own limit is hit, it switches the item sessions to a fallback model and goes on at once. On the weekly limit it ends the run, because that reset is days away.
4. A network drop is treated the same way: the supervisor probes the API address every 60 seconds and resumes the same item when it answers.

## Why it exists

On 2026-09-17 a run hit the limit at 01:00, with the reset at 03:20 and the window open until 06:17. The run stopped, about 3 hours went unused and the item in flight lost its work. On 2026-09-18 the opposite mistake: the supervisor stopped at 19:45 with 24% of the quota used and 1h35 of window left. The same day the internet dropped at 11:32 in the middle of an item, three attempts died in a row, and the circuit breaker shut the run down over a failure that was neither the item's nor the account's.

One thing found while writing this sheet: the forecast in step 2 has had no data since November. The usage reading was present in 176 of 197 item records in October, in 1 of 395 in November and in 0 of 541 in December. The cause was not investigated. Waiting after the limit is hit does not depend on that reading.

## Content angle

An agent that runs all night needs to know one thing a person never thinks about: when the meter resets. Stopping at the limit wastes the night, and so does stopping early out of caution.
