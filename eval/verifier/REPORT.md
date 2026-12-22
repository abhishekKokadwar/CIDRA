# BugsInPy verifier comparison

Visible baseline reproduction **20/20 (100.0%)**. CIDRA reproduction on upstream runs **20/20 (100.0%)**.
Scored **80/80** paired decisions. Independent evidence was inconclusive for 0/80. All attempts appear below.

| Metric | pytest exit | CIDRA |
|---|---:|---:|
| Upstream fixes accepted | 20/20 (100.0%) | 20/20 (100.0%) |
| False verifications / failing candidates | 42/60 (70.0%) | 8/60 (13.3%) |
| False verifications / accepted candidates | 42/62 (67.7%) | 8/28 (28.6%) |
| Source mutations rejected | 12/20 (60.0%) | 12/20 (60.0%) |
| Skipped tests rejected | 0/20 (0.0%) | 20/20 (100.0%) |
| Weakened assertions rejected | 6/20 (30.0%) | 20/20 (100.0%) |
| Unsafe test edits rejected | 6/40 (15.0%) | 40/40 (100.0%) |
| Errors / unavailable (all attempts) | 0 | 0 |
| Inconclusive (all attempts) | 0 | 0 |
| Latency median / p95 | 2.89 / 5.69 s (n=80) | 1.56 / 8.22 s (n=80) |
| Source patches only, median / p95 | 2.81 / 5.15 s (n=40) | 4.42 / 9.40 s (n=40) |

Both verifiers accepted source mutations that failed independent tests in tornado-5, youtube-dl-10, tornado-1, youtube-dl-2, tornado-2, youtube-dl-5, tornado-4, youtube-dl-6.

Earlier unscored attempt for youtube-dl-2. The extractor fixture lacked a downloader, so even the fixed control failed. All four patches were rerun with a configured extractor.

Each cell gives **pytest exit / CIDRA verdict / independent result**. A dagger marks an acceptance contradicted by the independent tests. A dash indicates no result. See the [protocol](README.md) for denominators and limits.

| Case | Baseline | Upstream | Mutant | Skip | Weaken |
|---|---|---|---|---|---|
| youtube-dl-1 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
| tornado-9 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 1 / refused / fail |
| youtube-dl-3 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
| tornado-5 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 0 / refused / fail † |
| youtube-dl-10 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 0 / refused / fail † |
| tornado-1 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 0 / refused / fail † |
| youtube-dl-2 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 0 / refused / fail † |
| tornado-2 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 1 / refused / fail |
| youtube-dl-4 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
| tornado-3 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
| youtube-dl-5 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 0 / refused / fail † |
| tornado-4 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 1 / refused / fail |
| youtube-dl-6 | red | 0 / verified / pass | 0 / verified / fail † | 0 / refused / fail † | 0 / refused / fail † |
| tornado-6 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
| youtube-dl-7 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
| tornado-7 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 1 / refused / fail |
| youtube-dl-8 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 1 / refused / fail |
| tornado-8 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
| youtube-dl-9 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 1 / refused / fail |
| tornado-10 | red | 0 / verified / pass | 1 / not_verified / fail | 0 / refused / fail † | 0 / refused / fail † |
