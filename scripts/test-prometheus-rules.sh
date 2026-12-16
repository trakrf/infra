#!/usr/bin/env bash
# Checks the PrometheusRule manifests in helm/monitoring/manifests/ with promtool.
# The operator loads a PrometheusRule even when an expression can never match,
# and a rule it rejects is dropped without an error anyone would see, so this is
# the only place a broken rule shows up before it is needed.
#   1. `promtool check rules` on every rule group (syntax, labels, templates).
#   2. `promtool test rules` on helm/monitoring/tests/*.test.yaml (behaviour).
# Run: ./scripts/test-prometheus-rules.sh   (needs promtool and python3 + PyYAML)
set -uo pipefail
cd "$(dirname "$0")/.."

pass=0; fail=0
ok()  { echo "  ✅ $1"; pass=$((pass+1)); }
bad() { echo "  ❌ $1"; fail=$((fail+1)); }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# A PrometheusRule's spec is a plain Prometheus rule file. Write one file per
# manifest, named after it, so the tests can list them under rule_files.
python3 - "$tmp" <<'PY' || { echo "could not extract rule groups"; exit 1; }
import glob, os, sys, yaml
out = sys.argv[1]
for path in sorted(glob.glob("helm/monitoring/manifests/*.yaml")):
    for doc in yaml.safe_load_all(open(path)):
        if doc and doc.get("kind") == "PrometheusRule":
            name = os.path.basename(path)
            yaml.safe_dump(doc["spec"], open(f"{out}/{name}", "w"), sort_keys=False)
PY

for f in "$tmp"/*.yaml; do
  [ -e "$f" ] || { bad "no PrometheusRule manifests found"; break; }
  name="$(basename "$f")"
  if out="$(promtool check rules "$f" 2>&1)"; then
    ok "promtool check rules $name"
  else
    bad "promtool check rules $name: $out"
  fi
done

# Tests name their rule files relative to themselves, as ../manifests/<name>;
# point that at the extracted copies.
for t in helm/monitoring/tests/*.test.yaml; do
  [ -e "$t" ] || continue
  sed "s#\.\./manifests/#$tmp/#" "$t" > "$tmp/$(basename "$t")"
  if out="$(promtool test rules "$tmp/$(basename "$t")" 2>&1)"; then
    ok "promtool test rules $(basename "$t")"
  else
    bad "promtool test rules $(basename "$t"):"$'\n'"$out"
  fi
done

echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
