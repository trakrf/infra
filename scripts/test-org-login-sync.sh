#!/usr/bin/env bash
# Tests helm/trakrf-mosquitto/files/sync-org-logins.sh against a real Postgres.
# Run: ./scripts/test-org-login-sync.sh   (needs docker)
#
# The script writes the broker's password and ACL files. A row that slips through
# can open every org's topics or stop the broker, so most of these are bad rows.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

pass=0; fail=0
check() { if eval "$2"; then echo "  ✅ $1"; pass=$((pass+1)); else echo "  ❌ $1"; fail=$((fail+1)); fi; }

c=org-login-sync-test-$$
trap 'docker rm -f "$c" >/dev/null 2>&1' EXIT
docker run -d --name "$c" -e POSTGRES_PASSWORD=x \
  -v "$PWD/helm/trakrf-mosquitto/files/sync-org-logins.sh:/sync.sh:ro" postgres:17-alpine >/dev/null || exit 1
in_c() { docker exec -i "$c" bash -c "$1"; }
sql() { in_c 'psql -U postgres -qAt -v ON_ERROR_STOP=1' <<<"$1"; }
files() { in_c 'cat /mosquitto/run/passwd /mosquitto/run/acl'; }
until_true() { for _ in $(seq 40); do eval "$1" && return 0; sleep 0.25; done; return 1; }
# TCP: during first start the server answers only on its socket.
until_true 'in_c "pg_isready -qh 127.0.0.1"' || { echo "postgres did not start" >&2; exit 1; }

in_c 'mkdir -p /mosquitto/{run,auth,config}
echo "trakrf-mqtt:base" > /mosquitto/auth/passwd
printf "user trakrf-mqtt\ntopic readwrite #\n" > /mosquitto/config/acl
cp /mosquitto/auth/passwd /mosquitto/config/acl /mosquitto/run/
printf "#!/bin/bash\ntrap \"echo hup >> /tmp/hups\" HUP\nwhile :; do sleep 0.1; done\n" > /tmp/mosquitto; chmod +x /tmp/mosquitto; touch /tmp/hups'
docker exec -d "$c" /tmp/mosquitto
docker exec -d -e SYNC_SECONDS=0.5 -e PGUSER=postgres "$c" bash -c 'bash /sync.sh > /tmp/log 2>&1'
hups() { in_c 'wc -l < /tmp/hups'; }

echo "before the migration:"
check "says it can't read the logins" "until_true 'in_c \"grep -q keeping.the.last.copy /tmp/log\"'"
check "leaves the service logins alone" '[ "$(files)" = "$(in_c "cat /mosquitto/auth/passwd /mosquitto/config/acl")" ] && [ "$(hups)" = 0 ]'

salt=AAAAAAAAAAAAAAAA; key=$(printf 'A%.0s' {1..86})
good="\$7\$101\$$salt\$$key=="
sql "CREATE SCHEMA trakrf; CREATE TABLE l (username text, password_hash text, access text, topic text);
CREATE FUNCTION trakrf.mqtt_broker_logins() RETURNS SETOF l LANGUAGE sql AS 'SELECT * FROM l';
INSERT INTO l VALUES ('org-a','$good','readwrite','org-a/#'), ('org-a.dev1','$good','read','org-a/dev1/#'),
  ('org-a.dev1','$good','write','org-a/dev1/+/reads'), ('org-a','$good','readwrite','trakrf.id/reader-1/#');"
echo "good rows:"
check "copies the logins and reloads once" "until_true '[ \"\$(hups)\" = 1 ]'"
out=$(files)
check "keeps the service login" 'grep -qx "trakrf-mqtt:base" <<<"$out"'
check "writes each login once" '[ "$(grep -c "^org-a.dev1:" <<<"$out")" = 1 ]'
check "writes both rules of a device login" 'grep -A2 "^user org-a.dev1$" <<<"$out" | grep -qx "topic read org-a/dev1/#" && grep -A2 "^user org-a.dev1$" <<<"$out" | grep -qx "topic write org-a/dev1/+/reads"'
check "allows one device on the older topic base" 'grep -qx "topic readwrite trakrf.id/reader-1/#" <<<"$out"'
sleep 1.5
check "doesn't reload when nothing changed" '[ "$(hups)" = 1 ]'

echo "bad rows:"
n=0
while IFS='|' read -r what values <&3; do   # not stdin: docker exec would eat the list
  sql "INSERT INTO l VALUES ($values);"; n=$((n+1))
  check "refuses $what" "until_true 'in_c \"tail -1 /tmp/log\" | grep -q \"sync, $n rules refused\"' && [ \"\$(files)\" = \"\$out\" ]"
done 3<<EOF
another org's topic|'org-a','$good','readwrite','org-b/#'
every topic|'org-a','$good','readwrite','#'
every device on the older base|'org-a','$good','readwrite','trakrf.id/#'
any device on the older base|'org-a','$good','read','trakrf.id/+/reads'
a longer slug's topic|'org-a','$good','read','org-ab/#'
a service login's name|'trakrf-mqtt','$good','readwrite','trakrf-mqtt/#'
a line break in a topic|'org-c','$good','read',E'org-c/x\ntopic readwrite #'
a line break in a name|E'org-c\nuser x','$good','read','org-c/#'
a colon in a name|'org-c:x','$good','read','org-c:x/#'
a malformed hash|'org-c','secret','read','org-c/#'
an expensive hash|'org-c','\$7\$20000\$$salt\$$key==','read','org-c/#'
an unknown access|'org-c','$good','deny','org-c/#'
a misplaced wildcard|'org-c','$good','read','org-c/#/x'
a missing hash|'org-c',NULL,'read','org-c/#'
EOF
check "ran all 14 of them" '[ "$n" = 14 ]'
check "never reloaded for them" '[ "$(hups)" = 1 ]'

echo "changes:"
sql "DELETE FROM l WHERE username = 'org-a.dev1';"
check "removes a deleted login and reloads" "until_true '! files | grep -q dev1 && [ \"\$(hups)\" = 2 ]'"
sql "DELETE FROM l;"
check "removes the last one, keeping the service login" "until_true '[ \"\$(files)\" = \"\$(in_c \"cat /mosquitto/auth/passwd /mosquitto/config/acl\")\" ]'"

echo
echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
