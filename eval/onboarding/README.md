# Does it work on a repository it has never seen?

Each of the 24 cases in [cases.json](cases.json) pins a public Python library and plants one bug
in it. Three pull requests follow: the genuine fix (upstream's own line), a change that leaves the
bug in, and one that weakens an assertion. `cidra check-pr` judges each with no install command, no
test command and no named target. A repository counts as correct only when all three verdicts are
right: **verified**, **not verified**, **refused**. No model and no key are used.

Automatic setup was developed on 12 repositories. The other 12 were held out: before the run only
their file lists and the lines to break had been read, and the cases were committed first
(`065993e`).

```bash
python -m eval.onboarding.run --repos worktrees/fresh --set heldout --out heldout.json
```

It needs Docker and network, and took 29 minutes for this set on two CPUs, with other work on the same machine. Name cases at
the end to run only those.

## Results

**Held-out set, first run: 4 of 12 repositories got all three verdicts right.** None of the 24 bad
patches verified, and all 12 weakened tests were refused. CIDRA was safe on these repositories but
often could not judge them without configuration. The raw data is in [heldout.json](heldout.json).

| Repository | Genuine fix | Why |
|---|---|---|
| xmltodict, mistune, schema, emoji | verified | |
| exceptiongroup | error | flit-scm ignored the version CIDRA read from the tags. **Fixed since.** |
| parse | not reproduced | Its settings use `--cov` and nothing declares pytest-cov. **Partly fixed since**: the tests run, but the run still ends with a collection error (exit 2), cause not investigated. |
| more-itertools | not reproduced | The suite ran past the 300 second limit. The verdict now says so and what to set. |
| packaging | not verified | No JUnit report could be read after the patch. A report above 5 MB is not read, which is the likely cause. |
| mdformat | not verified | 54 of 55 failing tests passed. The last fails on upstream's own code in the sandbox, and the verdict says to name targets. |
| typeguard | not verified | Two test modules fail to load on the base. Not investigated. |
| structlog | not reproduced | Bad case: its tests do not notice the planted bug. CIDRA's answer is right. |
| pluggy | not reproduced | Bad case: pytest itself runs on pluggy, so the planted bug breaks the test runner. |

The fixes were made after this run, so they do not change its score. A rerun of the two repositories
they were aimed at gave three right verdicts for exceptiongroup and not for parse
([followup.json](followup.json)). A new claim about unseen repositories needs new repositories.

**Development set.** With no configuration the repository's own suite passed in the sandbox for 5 of
12 before this work and 10 of 12 after. The others are click (24 tests need the `less` program) and
tomlkit (its cases are in a git submodule). Only cachetools, schedule and prettytable were also run
through all three pull requests, and all nine verdicts were right.

## What this does not show

- The bugs are one line each and were planted by hand. Real fixes are larger.
- The repositories are small, popular, well-kept libraries chosen by hand. None is an application
  with a database, a service or a system dependency.
- The wrong fix changes only a comment and the weakened test is a plain edit. The
  [verifier benchmark](../verifier/REPORT.md) has harder ones, and CIDRA misses some of them.
- One run per case, on one machine.
