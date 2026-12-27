#!/usr/bin/env bash
# Tests for scripts/ops-lib.sh. Run: ./scripts/test-ops-lib.sh
set -uo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/ops-lib.sh
source scripts/ops-lib.sh

pass=0; fail=0
ok()   { echo "  ✅ $1"; pass=$((pass+1)); }
bad()  { echo "  ❌ $1"; fail=$((fail+1)); }
check(){ if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (expected rc=$3, got rc=$2)"; fi; }

echo "require_env:"
require_env preview >/dev/null 2>&1; check "accepts preview" $? 0
require_env prod    >/dev/null 2>&1; check "accepts prod"    $? 0
require_env stage   >/dev/null 2>&1; check "accepts stage"   $? 0
require_env staging >/dev/null 2>&1; check "rejects staging" $? 1
require_env ""      >/dev/null 2>&1; check "rejects empty"   $? 1

echo "confirm_prod:"
confirm_prod preview "restart backend" >/dev/null 2>&1
check "no-ops for preview" $? 0

# Fails closed: stdin is not a tty and YES is unset.
confirm_prod prod "restart backend" </dev/null >/dev/null 2>&1
check "fails closed without a tty" $? 1

# YES=1 bypasses, even without a tty.
YES=1 confirm_prod prod "restart backend" </dev/null >/dev/null 2>&1
check "YES=1 bypasses" $? 0

# Interactive paths need a pty; `script` provides one.
if command -v script >/dev/null 2>&1; then
  script -qec 'source scripts/ops-lib.sh; confirm_prod prod act' /dev/null <<<'prod' >/dev/null 2>&1
  check "accepts typed 'prod' on a tty" $? 0
  script -qec 'source scripts/ops-lib.sh; confirm_prod prod act' /dev/null <<<'nope' >/dev/null 2>&1
  check "rejects wrong answer on a tty" $? 1
else
  echo "  ⏭  skipped tty tests (util-linux 'script' not found)"
fi

echo "cnpg_primary_pod:"

# Stub kubectl: a shell function shadows the real binary for the callee.
kubectl() { echo "trakrf-db-preview-1"; }
out=$(cnpg_primary_pod trakrf-preview 2>/dev/null); rc=$?
check "returns rc=0 when a primary exists" $rc 0
if [ "$out" = "trakrf-db-preview-1" ]; then
  ok "echoes the pod name"
else
  bad "echoes the pod name (got '$out')"
fi

# Real `-o name` output carries a `pod/` prefix; strip it, and take only the
# first line if more than one pod matches.
kubectl() { printf 'pod/trakrf-db-preview-2\npod/trakrf-db-preview-3\n'; }
out=$(cnpg_primary_pod trakrf-preview 2>/dev/null)
if [ "$out" = "trakrf-db-preview-2" ]; then
  ok "strips the pod/ prefix and keeps the first match"
else
  bad "strips the pod/ prefix and keeps the first match (got '$out')"
fi

# Empty stdout with exit 0 is how `-o name` reports "no pods matched".
kubectl() { echo -n ""; }
err=$(cnpg_primary_pod trakrf-preview 2>&1 >/dev/null); rc=$?
check "rejects an empty result" $rc 1
case "$err" in
  *"no CNPG primary found in trakrf-preview"*) ok "empty result says no CNPG primary" ;;
  *) bad "empty result says no CNPG primary (got '$err')" ;;
esac

# A hard kubectl failure (expired login, bad context) must not be swallowed,
# and must not be reported as a missing primary.
kubectl() {
  echo "Reauthentication failed. cannot prompt during non-interactive execution." >&2
  return 1
}
err=$(cnpg_primary_pod trakrf-preview 2>&1 >/dev/null); rc=$?
check "rejects a kubectl failure" $rc 1
case "$err" in
  *"no CNPG primary"*) bad "kubectl failure is not reported as no primary (got '$err')" ;;
  *) ok "kubectl failure is not reported as no primary" ;;
esac
case "$err" in
  *"Reauthentication failed"*) ok "kubectl failure passes kubectl's stderr through" ;;
  *) bad "kubectl failure passes kubectl's stderr through (got '$err')" ;;
esac
case "$err" in
  *"just gcp-auth"*) ok "kubectl failure points at just gcp-auth" ;;
  *) bad "kubectl failure points at just gcp-auth (got '$err')" ;;
esac

cnpg_primary_pod >/dev/null 2>&1
check "rejects a missing namespace arg" $? 1

unset -f kubectl

echo "db_psql:"

# Stub kubectl to print the argv it was handed, one arg per line, so the
# assertions below pin the exact command that reaches the primary.
kubectl() { printf '%s\n' "$@"; }

# --- non-superuser interactive (the default path) ---
out=$(db_psql trakrf-preview trakrf-db-preview-1 trakrf-migrate 2>/dev/null)
case "$out" in
  *"PGOPTIONS=-c role=trakrf-migrate"*) ok "interactive sets the role via PGOPTIONS" ;;
  *) bad "interactive sets the role via PGOPTIONS (got: $(echo "$out" | tr '\n' ' '))" ;;
esac
case "$out" in
  *"-it"*) ok "interactive allocates a tty" ;;
  *)       bad "interactive allocates a tty" ;;
esac
if ! printf '%s' "$out" | grep -q -- "ON_ERROR_STOP"; then
  ok "interactive does not pass a query"
else
  bad "interactive does not pass a query"
fi

# --- non-superuser one-shot query ---
out=$(db_psql trakrf-prod trakrf-db-prod-1 trakrf-migrate "SELECT 1" 2>/dev/null)
case "$out" in
  *"PGOPTIONS=-c role=trakrf-migrate"*) ok "query mode sets the role via PGOPTIONS" ;;
  *) bad "query mode sets the role via PGOPTIONS" ;;
esac
if printf '%s' "$out" | grep -qx "SELECT 1"; then
  ok "query mode forwards the query verbatim"
else
  bad "query mode forwards the query verbatim"
fi
if printf '%s' "$out" | grep -qx "ON_ERROR_STOP=1"; then
  ok "query mode stops on error"
else
  bad "query mode stops on error"
fi
# -i, not -it: a tty on a piped/scripted call makes psql emit control
# characters into the captured output.
if printf '%s' "$out" | grep -qx -- "-i"; then
  ok "query mode uses -i (no tty)"
else
  bad "query mode uses -i (no tty)"
fi

# --- superuser opt-in ---
out=$(db_psql trakrf-preview trakrf-db-preview-1 postgres 2>/dev/null)
if printf '%s' "$out" | grep -q "PGOPTIONS"; then
  bad "superuser mode sets no role (raw postgres session)"
else
  ok "superuser mode sets no role (raw postgres session)"
fi

# A query containing spaces, a semicolon and quotes must survive as ONE
# argument — word-splitting it would send psql a truncated statement, or
# execute the tail as a separate one.
metaquery="SELECT 'a b'; -- ; drop"
out=$(db_psql trakrf-preview p trakrf-migrate "$metaquery" 2>/dev/null)
if printf '%s' "$out" | grep -qxF "$metaquery"; then
  ok "query with spaces/quotes stays a single argument"
else
  bad "query with spaces/quotes stays a single argument (got: $(printf '%s' "$out" | tr '\n' '|'))"
fi

db_psql "" pod trakrf-migrate >/dev/null 2>&1
check "rejects a missing namespace" $? 1
db_psql ns "" trakrf-migrate >/dev/null 2>&1
check "rejects a missing pod" $? 1
db_psql ns pod "" >/dev/null 2>&1
check "rejects a missing role" $? 1

unset -f kubectl

echo "argocd_automated_get:"

kubectl() { echo '{"prune":true,"selfHeal":true}'; }
out=$(argocd_automated_get trakrf-backend-preview); rc=$?
check "returns rc=0 when the app has a policy" $rc 0
if [ "$out" = '{"prune":true,"selfHeal":true}' ]; then
  ok "echoes the policy verbatim"
else
  bad "echoes the policy verbatim (got '$out')"
fi

# An app with no automated sync configured: jsonpath yields nothing. That is
# a real state, not an error — verify-drift-check must restore it as-is
# rather than inventing a policy the Application never had.
kubectl() { echo -n ""; }
out=$(argocd_automated_get trakrf-backend-preview); rc=$?
check "returns rc=0 when automated is unset" $rc 0
if [ -z "$out" ]; then
  ok "echoes nothing when automated is unset"
else
  bad "echoes nothing when automated is unset (got '$out')"
fi

argocd_automated_get >/dev/null 2>&1
check "rejects a missing app name" $? 1

unset -f kubectl

echo "argocd_automated_set:"

# Print the argv so the assertions pin the exact patch payload. Getting the
# restore payload wrong is the failure that leaves an environment with its
# automated sync silently switched off.
kubectl() { printf '%s\n' "$@"; }

out=$(argocd_automated_set trakrf-backend-preview null 2>/dev/null)
if printf '%s' "$out" | grep -qF '"automated":null'; then
  ok "suspends with automated:null"
else
  bad "suspends with automated:null (got: $(printf '%s' "$out" | tr '\n' ' '))"
fi

out=$(argocd_automated_set trakrf-backend-preview '{"prune":true,"selfHeal":true}' 2>/dev/null)
if printf '%s' "$out" | grep -qF '"automated":{"prune":true,"selfHeal":true}'; then
  ok "restores a captured policy verbatim"
else
  bad "restores a captured policy verbatim (got: $(printf '%s' "$out" | tr '\n' ' '))"
fi

# A policy that was unset is restored by patching null, not by emitting
# broken JSON from an empty string.
out=$(argocd_automated_set trakrf-backend-preview "" 2>/dev/null)
if printf '%s' "$out" | grep -qF '"automated":null'; then
  ok "treats an empty policy as null"
else
  bad "treats an empty policy as null (got: $(printf '%s' "$out" | tr '\n' ' '))"
fi

argocd_automated_set "" null >/dev/null 2>&1
check "rejects a missing app name" $? 1

# Regression, and the reason these functions prefix their locals `_ac_`.
# Bash `local` is dynamically scoped, so a plain `local policy` here shadows
# a caller's `$policy` for the duration of the call — including inside a trap
# handler that fires mid-call. verify-drift-check saves the old sync policy in
# exactly such a variable and restores it from a trap; with the names
# colliding, an interrupt during `argocd_automated_set "$app" null` made the
# handler read `policy=null` out of this function's frame and "restore" that,
# leaving automated sync switched off. Invisible by inspection, so pinned.
policy='{"prune":true,"selfHeal":true}'
app='caller-app'
kubectl() { :; }
argocd_automated_set some-other-app null >/dev/null 2>&1
if [ "$policy" = '{"prune":true,"selfHeal":true}' ]; then
  ok "does not shadow a caller's \$policy"
else
  bad "does not shadow a caller's \$policy (became '$policy')"
fi
argocd_automated_get some-other-app >/dev/null 2>&1
if [ "$app" = 'caller-app' ]; then
  ok "does not shadow a caller's \$app"
else
  bad "does not shadow a caller's \$app (became '$app')"
fi
unset policy app

unset -f kubectl

echo "port_forward_start / port_forward_stop:"

# Stub kubectl as a real script on PATH: port_forward_start backgrounds it,
# and the background process must be a separate pid we can watch die.
pfdir=$(mktemp -d)
pfstub() { printf '#!/usr/bin/env bash\n%s\n' "$1" > "$pfdir/kubectl"; chmod +x "$pfdir/kubectl"; }
oldpath=$PATH; PATH="$pfdir:$PATH"

# Happy path: kubectl announces its port the way the real one does, then holds.
pfstub 'echo "argv: $*" >&2; echo "Forwarding from 127.0.0.1:54321 -> 5432"; echo "Forwarding from [::1]:54321 -> 5432"; exec sleep 30'
port_forward_start trakrf-preview trakrf-db-preview-1 5432 2>/dev/null; rc=$?
check "returns rc=0 once the forward is up" $rc 0
if [ "${PF_PORT:-}" = "54321" ]; then ok "parses the local port"; else bad "parses the local port (got '${PF_PORT:-}')"; fi
pid=${PF_PID:-}
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then ok "forward is running"; else bad "forward is running"; fi
if grep -q -- "pod/trakrf-db-preview-1 :5432" "$PF_LOG"; then
  ok "asks kubectl for a free local port (:5432)"
else
  bad "asks kubectl for a free local port (:5432) (log: $(tr '\n' ' ' < "$PF_LOG"))"
fi
log=$PF_LOG
port_forward_stop
sleep 0.2
if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then ok "stop kills the forward"; else bad "stop kills the forward"; fi
if [ ! -e "$log" ]; then ok "stop removes the log"; else bad "stop removes the log"; fi
port_forward_stop; check "stop is idempotent" $? 0

# kubectl dies before forwarding (RBAC denied, bad pod): fail with its stderr.
pfstub 'echo "error: pods \"x\" is forbidden: cannot create resource pods/portforward" >&2; exit 1'
err=$(port_forward_start trakrf-prod x 5432 2>&1); rc=$?
check "fails when kubectl exits early" $rc 1
case "$err" in
  *forbidden*) ok "early failure passes kubectl's stderr through" ;;
  *) bad "early failure passes kubectl's stderr through (got '$err')" ;;
esac

# kubectl hangs without ever forwarding: time out and leave nothing running.
pfstub 'exec sleep 30'
PF_TIMEOUT=1 port_forward_start trakrf-prod x 5432 >/dev/null 2>&1; rc=$?
check "times out when no port is announced" $rc 1
if [ -z "${PF_PID:-}" ] && ! pgrep -f "$pfdir/kubectl" >/dev/null; then
  ok "timeout leaves no forward running"
else
  bad "timeout leaves no forward running"
fi

port_forward_start trakrf-prod "" 5432 >/dev/null 2>&1
check "rejects a missing pod" $? 1

PATH=$oldpath; rm -rf "$pfdir"

# The psql/psql-super recipes assemble their QUERY argument in the justfile,
# not here, so ops-lib stubs cannot reach that logic. `just --dry-run` renders
# the recipe body (to stderr) without running it, which is enough to assert
# the assembled script is well-formed.
#
# Regression: an interpolation of QUERY written inside a COMMENT in the recipe
# body is expanded by just like any other, so a multi-line query spilled past
# the leading # and its remaining lines executed as shell ("SELECT: command
# not found"). Single-line queries hid it completely.
echo "justfile psql recipes:"
if command -v just >/dev/null 2>&1; then
  mq=$'SELECT \'a\', "B"\nFROM t\nWHERE x IN (\'r\',\'p\'); -- $notavar `notacmd`'
  for recipe in psql psql-super; do
    body=$(just --dry-run "$recipe" preview "$mq" 2>&1 >/dev/null) || body=""
    if [ -z "$body" ]; then
      bad "$recipe: --dry-run produced a body"
      continue
    fi
    if printf '%s\n' "$body" | bash -n 2>/dev/null; then
      ok "$recipe: multi-line query renders a syntactically valid script"
    else
      bad "$recipe: multi-line query renders a syntactically valid script"
    fi
    # End-to-end: run the real recipe with a stub kubectl first on PATH, and
    # confirm the query reaches psql as ONE argument, byte-for-byte.
    stubdir=$(mktemp -d)
    {
      echo '#!/usr/bin/env bash'
      # `get pod` is cnpg_primary_pod resolving the primary; anything else is
      # the exec, whose argv we print one-per-line for inspection.
      echo 'case " $* " in *" get "*) echo fakepod ;; *) printf "%s\n" "$@" ;; esac'
    } > "$stubdir/kubectl"
    chmod +x "$stubdir/kubectl"

    argv=$(PATH="$stubdir:$PATH" YES=1 just "$recipe" preview "$mq" 2>/dev/null)
    rm -rf "$stubdir"

    # The query is the final argument, so compare the tail of the argv dump.
    got=$(printf '%s\n' "$argv" | tail -n "$(printf '%s\n' "$mq" | wc -l)")
    if [ "$got" = "$mq" ]; then
      ok "$recipe: query reaches psql as one intact argument"
    else
      bad "$recipe: query reaches psql as one intact argument (got '$got')"
    fi
  done
else
  echo "  ⏭  skipped (just not found)"
fi

# psql-ro runs a LOCAL psql through a port-forward. Stub both: kubectl answers
# the primary lookup and fakes a forward; psql prints its argv. Asserts the
# query arrives intact, the right port/role are used, and no forward survives.
echo "justfile psql-ro recipe:"
if command -v just >/dev/null 2>&1; then
  stubdir=$(mktemp -d)
  cat > "$stubdir/kubectl" <<'STUB'
#!/usr/bin/env bash
case " $* " in
  *" port-forward "*) echo "Forwarding from 127.0.0.1:40123 -> 5432"; exec sleep 30 ;;
  *) echo pod/fakepod ;;
esac
STUB
  printf '#!/usr/bin/env bash\nprintf "PGPASSWORD=%%s\\n" "$PGPASSWORD"; printf "%%s\\n" "$@"\n' > "$stubdir/psql"
  chmod +x "$stubdir/kubectl" "$stubdir/psql"
  argv=$(PATH="$stubdir:$PATH" TRAKRF_READONLY_DB_PASSWORD_PREVIEW=s3cret \
         just psql-ro preview "$mq" 2>/dev/null); rc=$?
  check "psql-ro: exits 0" $rc 0
  got=$(printf '%s\n' "$argv" | tail -n "$(printf '%s\n' "$mq" | wc -l)")
  if [ "$got" = "$mq" ]; then ok "psql-ro: query reaches psql intact"; else bad "psql-ro: query reaches psql intact (got '$got')"; fi
  for want in 40123 trakrf-readonly PGPASSWORD=s3cret ON_ERROR_STOP=1; do
    if printf '%s\n' "$argv" | grep -qx -- "$want"; then ok "psql-ro: passes $want"; else bad "psql-ro: passes $want"; fi
  done
  if pgrep -f "$stubdir/kubectl" >/dev/null; then bad "psql-ro: forward torn down on exit"; else ok "psql-ro: forward torn down on exit"; fi
  (PATH="$stubdir:$PATH"; unset TRAKRF_READONLY_DB_PASSWORD_PROD; just psql-ro prod "SELECT 1" >/dev/null 2>&1)
  check "psql-ro: fails without the password var" $? 1
  rm -rf "$stubdir"
else
  echo "  ⏭  skipped (just not found)"
fi

echo
echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
