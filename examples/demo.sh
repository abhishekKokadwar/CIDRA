#!/usr/bin/env bash
# Three pull requests claim to fix the same failing test. One does, one does not, and one
# edits the test instead. CIDRA must tell them apart. No model, no key and nothing is
# pushed: everything happens in a temporary repository. Needs git, Docker and `cidra`.
#
#   bash examples/demo.sh
set -euo pipefail
sample=$(cd "$(dirname "$0")/check-pr" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git init -q -b main "$work/repo"
cd "$work/repo"
git config user.name Demo
git config user.email demo@example.invalid
git config commit.gpgsign false
git config core.autocrlf false

cp "$sample/test_calc.py" .
printf 'def add(a, b):\n    return a - b\n' > calc.py
git add .
git commit -qm "add() subtracts, so its test fails"

git switch -qc genuine-fix main
cp "$sample/calc.py" .
git commit -qam "Add the operands"

git switch -qc wrong-fix main
printf 'def add(a, b):\n    return a * b\n' > calc.py
git commit -qam "Multiply the operands"

git switch -qc weakened-test main
sed 's/==/!=/' "$sample/test_calc.py" > test_calc.py
git commit -qam "Make the test pass"

check() {  # <branch> <the verdict it must get>
  local status=0 verdict
  echo "=== $1"
  GITHUB_OUTPUT="$work/$1" cidra check-pr --base main --head "$1" --out "$work/$1.md" >"$work/$1.log" 2>&1 || status=$?
  verdict=$(sed -n 's/^verdict=//p' "$work/$1" 2>/dev/null || true)
  if [ "$verdict" != "$2" ]; then
    cat "$work/$1.log"
    echo "expected $2, got ${verdict:-no verdict}"
    exit 1
  fi
  sed '/<details>/,$d' "$work/$1.md"
  grep '(target)' "$work/$1.md" || true
  echo "verdict=$verdict, exit $status"
}
check genuine-fix verified
check wrong-fix not_verified
check weakened-test refused
echo "=== all three verdicts are right"
