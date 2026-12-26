# Evaluations

Start with `python eval/results_table.py` from the repository root. This reads committed JSON locally and prints the BugsInPy table in [RESULTS.md](RESULTS.md). It makes no model calls.

- Put practice cases and stub responses in [fixtures/](fixtures/). See [the fixture spec](../docs/5_fixtures.md).
- Follow [the corpus guide](corpus/README.md) for real repository cases. Keep held-out checks separate from inputs available to the patch generator.
- Use [onboarding/](onboarding/README.md) to check that CIDRA sets up and judges public repositories with no configuration.
- Use [adversarial/](adversarial/) for sandbox containment and [security_fixtures/](security_fixtures/) for security regressions.
- Keep raw evidence in [results/](results/). Give each run a distinct name and document its method and limitations in the report. `measure.py` can incur model charges.

[benchmarks.yml](../.github/workflows/benchmarks.yml) runs the [verifier benchmark](verifier/README.md) and the held-out [onboarding](onboarding/README.md) sets every week, free of model calls. It fails when CIDRA judges a patch worse than the results committed here, and opens an issue. The onboarding cases install the newest packages from PyPI, so a new release of one can also cause a failure: check that before blaming CIDRA.

Run `python -m pytest tests/unit/test_results_report.py` after updating the report. For product regressions, add a [pytest test](../tests/README.md) that can run independently of paid evaluations.
