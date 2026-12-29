#!/usr/bin/env bash
# Copies the org logins from the database into the broker's password and ACL files,
# and tells the broker to reload when they change. The broker never waits for the
# database: if it is down, the last copy stays in use.
# Tested by scripts/test-org-login-sync.sh.
set -uo pipefail

RUN=/mosquitto/run
BASE_PASSWD=/mosquitto/auth/passwd   # the service logins
BASE_ACL=/mosquitto/config/acl
umask 077

# A bad line could stop the broker or open another org's topics, so rows are checked
# here too. A rule must sit under the login's own slug, or name one device on the older
# `trakrf.id/<id>/` base; that the device is the org's is for the app to check. A hash may cost at most 999
# rounds, because a reload checks every connected device again and blocks meanwhile.
read -r -d '' SQL <<'SQL'
WITH r AS (SELECT * FROM trakrf.mqtt_broker_logins()),
good AS (
  SELECT * FROM r
  WHERE username ~ '^[a-z0-9][a-z0-9._-]*$'
    AND username <> ALL (string_to_array(:'reserved', ','))
    AND password_hash ~ '^\$7\$[1-9][0-9]{0,2}\$[A-Za-z0-9+/]{16}\$[A-Za-z0-9+/]{86}==$'
    AND access IN ('read', 'write', 'readwrite')
    AND (starts_with(topic, split_part(username, '.', 1) || '/') OR topic ~ '^trakrf\.id/[^+#/]+/')
    AND topic ~ '^[!-~]([ -~]*[!-~])?$'
    AND topic ~ '^([^+#/]*|\+)(/([^+#/]*|\+))*(/#)?$'
),
logins AS (
  SELECT username, password_hash,
         string_agg(format('topic %s %s', access, topic), E'\n' ORDER BY topic, access) AS rules
  FROM good GROUP BY 1, 2
)
SELECT coalesce(string_agg(username || ':' || password_hash, E'\n' ORDER BY username), '')
  || E'\n---\n'
  || coalesce(string_agg(E'\nuser ' || username || E'\n' || rules, E'\n' ORDER BY username), '')
  || E'\n---\n'
  || (SELECT count(*) FROM r) - (SELECT count(*) FROM good)
FROM logins;
SQL

state=""
say() { [ "$1" = "$state" ] || echo "$1"; state=$1; }   # log changes, not every pass

sync_once() {
  local out reserved skipped p
  reserved=$(cut -d: -f1 "$BASE_PASSWD" | paste -sd, -)
  # `timeout`, because a query to a dead node never returns by itself.
  if ! out=$(timeout 10 psql -XAtq -v ON_ERROR_STOP=1 -v reserved="$reserved" <<<"$SQL" 2>&1); then
    say "can't read the org logins, keeping the last copy: ${out%%$'\n'*}"
    return
  fi
  skipped=${out##*$'\n'}
  { cat "$BASE_PASSWD"; echo; sed '/^---$/,$d' <<<"$out"; } | sed '/^$/d' > "$RUN/passwd.new"
  { cat "$BASE_ACL"; sed '1,/^---$/d' <<<"$out" | sed '/^---$/,$d'; } > "$RUN/acl.new"
  say "org logins in sync, $skipped rules refused"
  if cmp -s "$RUN/passwd" "$RUN/passwd.new" && cmp -s "$RUN/acl" "$RUN/acl.new"; then return; fi
  mv "$RUN/acl.new" "$RUN/acl"
  mv "$RUN/passwd.new" "$RUN/passwd"
  for p in /proc/[0-9]*; do
    if [ "$(cat "$p/comm" 2>/dev/null)" = mosquitto ]; then kill -HUP "${p#/proc/}"; fi
  done
  echo "org logins changed, broker reloaded"
}

trap 'exit 0' TERM
while true; do
  # First, so a broker that is just starting is ready for the signal.
  sleep "$SYNC_SECONDS" & wait $!
  sync_once
done
