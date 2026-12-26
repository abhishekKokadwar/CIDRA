# Does it work on a repository it has never seen?

Each of the 35 cases in [cases.json](cases.json) pins a public Python library and plants one bug
in it. Three pull requests follow: the genuine fix (upstream's own line), a change that leaves the
bug in, and one that weakens an assertion. `cidra check-pr` judges each with no install command, no
test command and no named target. A repository counts as correct only when all three verdicts are
right: **verified**, **not verified**, **refused**. No model and no key are used.

Automatic setup was developed on 12 repositories. The others were held out: before a set's first run
only its file lists and the lines to break had been read, and its cases were committed. The first
held-out set (12) led to fixes, so a second one (11) was then chosen to test the result.

```bash
python -m eval.onboarding.run --repos worktrees/fresh --set heldout --out heldout.json
```

It needs Docker and network. The first held-out set took 29 minutes on two CPUs, the second 6. Name cases at
the end to run only those.

## Results

| Repositories with all three verdicts right | Before automatic setup | With it |
|---|---:|---:|
| First held-out set | 4 of 12 | 4 of 12 |
| Second held-out set | 2 of 11 | 5 of 11 |

**Automatic setup helped on the second set and not on the first.** It got everything right that the
earlier version did, on both. "Before" is `d5f9d93` for the first set and `e2044a5` for the second;
the setup code is the same in both. With 23 repositories this shows a direction, not a rate. Most
unseen repositories still need configuration. Neither version verified a bad patch (0 of 92) and
both refused every weakened test (46 of 46).

### Second held-out set

| Repository | Before | With automatic setup | Why |
|---|---|---|---|
| tomli, addict | right | right | |
| marshmallow, environs | not reproduced, not verified | **right** | The tests' packages are in a dependency group. |
| inflect | error | **right** | The version comes from git tags. |
| toolz | not verified | not verified | 3 of 4 failing tests pass. The last also fails on upstream's own code in the sandbox. The verdict says to name targets. |
| glom | not verified | not verified | 2 of 3 failing tests pass. The last, a command-line test, stays red. Not investigated. |
| jmespath.py, w3lib, parsel, idna | not verified | not verified | pytest stops while loading the tests (exit 2). Not investigated. |

Raw data: [with setup](heldout2.json), [before](heldout2-main.json).

The files name the commit measured. Those with automatic setup were rebased when they merged, so their
hashes are not on `main`; the `cidra/` measured in the second set is identical to that at `72af761`.

### First held-out set

**First run: 4 of 12 repositories got all three verdicts right.** None of the 24 bad
patches verified, and all 12 weakened tests were refused. CIDRA was safe on these repositories but
often could not judge them without configuration. Raw data: [with setup](heldout.json), [before](heldout-main.json).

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
([followup.json](followup.json)).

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
