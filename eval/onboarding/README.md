# Does it work on a repository it has never seen?

Each of the 67 cases in [cases.json](cases.json) pins a public Python library and plants one bug
in it. Three pull requests follow: the genuine fix (upstream's own line), a change that leaves the
bug in, and one that weakens an assertion. `cidra check-pr` judges each with no install command, no
test command and no named target. A repository counts as correct only when all three verdicts are
right: **verified**, **not verified**, **refused**. No model and no key are used.

Automatic setup was developed on 12 repositories. The other 55 were held out, in four sets. Each set's
cases were committed before its first run, when only its file lists and the lines to break had been
read. After that run a set is no longer unseen: its failures led to fixes, and a new set was chosen to
test them.

- **Sets 1 and 2** (12 and 11) were chosen by hand from small, well-known libraries.
- **Sets 3 and 4** (16 each) are the fairer test. They come from one seeded random order of the 5,000 most
  downloaded PyPI packages, taking pure Python projects on GitHub with a release since 2023, one per owner.
  Stub packages and the large vendor monorepos were left out, and so were packages with no equality
  assertion to weaken or no line to break, portkey-ai (needs API keys), pytest itself and cli-exit-tools.

```bash
python -m eval.onboarding.run --repos worktrees/fresh --set heldout4 --out heldout4.json
```

It needs Docker and network. A set takes 6 to 45 minutes on two CPUs. Name cases at the end to run only
those. `--paste` also judges with the `targets` block that a verdict offers.

## Results

First runs, with no configuration:

| Repositories with all three verdicts right | Before the change tested | With it |
|---|---:|---:|
| First held-out set | 4 of 12 | 4 of 12 |
| Second held-out set | 2 of 11 | 5 of 11 |
| Third held-out set | 3 of 16 | 4 of 16 |
| Fourth held-out set | 5 of 16 | 6 of 16 |

**On random packages CIDRA got 10 of 32 right on first sight, and 8 of 32 before.** Reading more of a
repository's own setup helps, but the gain is small: most unseen repositories still need one setting.
No version verified a bad patch (0 of 220) and all refused every weakened test (110 of 110).

The change tested differs by row. Sets 1 and 2 tested automatic setup itself. Set 3 tested installing the
test packages a repository names anywhere (tox, nox, CI jobs, lock files). Set 4 tested that plus running
the tests the project's own CI runs. The files name the commit measured. Those commits were rebased when
they merged, so their hashes are not on `main`.

### What still stops it

With the current code 13 of the 32 random packages are right without configuration. These are the other 19:

| Cause | Repositories | What to do |
|---|---|---|
| **The fix works, but other tests are red before and after it.** Often they need the network, a program or an optional package the sandbox does not have. | pydantic-settings, requests-oauthlib, pyngrok, pyproject-api, mcp-for-blender, sqlalchemy-redshift, cashews, formulas, alpaca-py, hatch-fancy-pypi-readme, jaraco-text, sshtunnel, datacontract-cli | Set `targets`. The verdict prints the block to paste. |
| A module that CIDRA cannot find a package for | xyzservices (conda only), pyasynchat (the standard library's own `test` package) | Set `install_command`, where a package exists. |
| Django settings or a file the build writes | django-js-asset, django-autocomplete-light, drf-yasg, alchemlyb | Set `test_command` or `install_command`. |

CIDRA does not ignore the red tests by itself. It cannot tell a test that was always red from one the pull
request was meant to fix, so it says "not verified" and asks.

**Pasting the printed block worked on all 13.** The genuine fix verified and the wrong one did not. So with at
most one paste, 26 of the 32 random packages are judged right by the current code. That is not a first-sight
score: these sets were used to find the fixes. `--paste` repeats the check, and the weekly benchmark runs it.

The block lists the tests this patch turned green. A person must check that these are the tests the pull
request is meant to fix: a patch that fixes half of a problem would list only that half.

### After the fixes

The same sets again with the current code. **These sets were used to find the fixes, so this is not
evidence about unseen repositories.** The data comes from GitHub's runners, where the weekly benchmark
compares with it. A slower machine can differ: on two CPUs the install of datacontract-cli passed the
300 second limit.

| Set | First run | Now | Raw data |
|---|---:|---:|---|
| First | 4 of 12 | 8 of 12 | [now](heldout-now.json) |
| Second | 5 of 11 | 10 of 11 | [now](heldout2-now.json) |
| Third | 4 of 16 | 6 of 16 | [now](heldout3-now.json) |
| Fourth | 6 of 16 | 7 of 16 | [now](heldout4-now.json) |

Three of the misses in the first two sets are bad cases: no test of structlog, w3lib or pluggy can show
the planted bug, so "not reproduced" is right.

### Fourth held-out set

Gained: msgraph-core and hupper. **Lost: pydantic-collections**, because CIDRA installed a package that
only some entries of the CI matrix use. Such steps are ignored since. Raw data: [with the
change](heldout4.json), [before](heldout4-main.json).

### Third held-out set

Gained: deepdiff. Raw data: [with the change](heldout3.json), [before](heldout3-main.json). What stopped
logical-unification and cerberus was fixed afterwards: their test folders are named only in the CI job or
the tox file, and plain `pytest` also collected files that cannot load.

### Second held-out set

| Repository | Before | With automatic setup | Why |
|---|---|---|---|
| tomli, addict | right | right | |
| marshmallow, environs | not reproduced, not verified | **right** | The tests' packages are in a dependency group. |
| inflect | error | **right** | The version comes from git tags. |
| toolz | not verified | not verified | 3 of 4 failing tests pass. The last also fails on upstream's own code in the sandbox. The verdict says to name targets. |
| glom | not verified | not verified | 2 of 3 failing tests pass. The last, a command-line test, stays red. **Fixed since.** |
| jmespath.py, parsel, idna | not verified | not verified | pytest stopped while loading the tests (exit 2). **Fixed since.** |
| w3lib | not verified | not verified | The same, and a bad case: no test reaches the planted bug. |

Raw data: [with setup](heldout2.json), [before](heldout2-main.json).

### First held-out set

**First run: 4 of 12 repositories got all three verdicts right.** None of the 24 bad
patches verified, and all 12 weakened tests were refused. CIDRA was safe on these repositories but
often could not judge them without configuration. Raw data: [with setup](heldout.json), [before](heldout-main.json).

| Repository | Genuine fix | Why |
|---|---|---|
| xmltodict, mistune, schema, emoji | verified | |
| exceptiongroup | error | flit-scm ignored the version CIDRA read from the tags. **Fixed since.** |
| parse | not reproduced | Its settings use `--cov` and nothing declares pytest-cov. **Fixed since.** |
| more-itertools | not reproduced | The planted bug makes a test loop forever, so the run hits the 300 second limit. The verdict says so. |
| packaging | not verified | No JUnit report could be read after the patch. A report above 5 MB is not read, which was the likely cause. **Fixed since**, the limit is 25 MB. |
| mdformat | not verified | 54 of 55 failing tests passed. The last fails on upstream's own code in the sandbox, and the verdict says to name targets. |
| typeguard | not verified | Two test modules failed to load on the base. **Fixed since.** |
| structlog | not reproduced | Bad case: its tests do not notice the planted bug. CIDRA's answer is right. |
| pluggy | not reproduced | Bad case: pytest itself runs on pluggy, so the planted bug breaks the test runner. |

**Development set.** With no configuration the repository's own suite passed in the sandbox for 5 of
12 before this work and 10 of 12 after. The others are click (24 tests need the `less` program) and
tomlkit (its cases are in a git submodule). Only cachetools, schedule and prettytable were also run
through all three pull requests, and all nine verdicts were right.

## What this does not show

- The bugs are one line each and were planted by hand. Real fixes are larger.
- All are popular libraries. None is an application with a database, a service or a system dependency.
  32 random packages give a range of roughly 18 to 49 percent, not a rate.
- The wrong fix changes only a comment and the weakened test is a plain edit. The
  [verifier benchmark](../verifier/REPORT.md) has harder ones, and CIDRA misses some of them.
- One run per case, on one machine.
