# Check a small fix

For pull requests, copy [cidra-check.yml](cidra-check.yml) into your repository's `.github/workflows/`. The [quick start](../README.md#quick-start) explains permissions and verdicts.

To try the CLI, install the pinned CLI and build the sandbox image from the quick start. With Docker running and Git configured, run these Bash commands from the CIDRA root. They create a temporary repository and leave the sample files untouched.

```bash
(
set -e
sample="$PWD/examples/check-pr"
demo=$(mktemp -d)
git init -q -b main "$demo"
cd "$demo"
cp "$sample/test_calc.py" .
printf 'def add(a, b):\n    return a - b\n' > calc.py
git add calc.py test_calc.py
git commit -qm "Reproduce incorrect addition"
git switch -c my-fix-branch
cp "$sample/calc.py" .
git commit -qam "Add the operands"
cidra check-pr --base main --head my-fix-branch
)
```

On `main`, adding 1 and 2 returns −1. The fix returns 3. Look for `test_calc::test_add` changing from **failed** to **passed** in the evidence. This example needs no model key.
