#!/usr/bin/env bash
# Asserts the trakrf-backend IngressRoute never publishes /metrics. The backend
# serves Prometheus metrics on the same router as the API; Prometheus scrapes the
# Service in-cluster, so the public host must not route that path.
# Run: ./scripts/test-backend-ingress.sh
set -uo pipefail
cd "$(dirname "$0")/.."

pass=0; fail=0
ok()  { echo "  ✅ $1"; pass=$((pass+1)); }
bad() { echo "  ❌ $1"; fail=$((fail+1)); }

for k in eks aks gke; do
  [ -f "helm/trakrf-backend/values-$k.yaml" ] || continue
  out="$(helm template helm/trakrf-backend \
    -f helm/trakrf-backend/values.yaml -f "helm/trakrf-backend/values-$k.yaml" \
    --set ingress.enabled=true \
    --set 'ingress.routes[0].name=public' \
    --set 'ingress.routes[0].host=app.example.test' \
    --set 'ingress.routes[0].secretName=app-example-test-tls' 2>&1)" || { bad "$k: helm template failed: $out"; continue; }

  matches="$(printf '%s\n' "$out" | grep -E '^\s*- match:')"
  if [ -z "$matches" ]; then
    bad "$k: no IngressRoute match rendered"
    continue
  fi
  if printf '%s\n' "$matches" | grep -v -q '!Path(`/metrics`)'; then
    bad "$k: an IngressRoute match routes /metrics publicly: $(printf '%s' "$matches" | tr -s ' ')"
  else
    ok "$k: every IngressRoute match excludes /metrics"
  fi
  if printf '%s\n' "$matches" | grep -q 'Host(`app.example.test`)'; then
    ok "$k: host still matched"
  else
    bad "$k: host missing from match"
  fi
done

# Stage's public host must require our own client certificate; Cloudflare's
# addresses alone don't prove the request passed the Access sign-in. Rendered from
# the root chart, so a value lost on the way to the child chart fails here.
if root="$(helm template t argocd/root --set cluster=gke --set originPullCaPem=test-ca 2>&1)"; then
  # Captured first: a crash in here would otherwise print no failure and pass.
  checks="$(python3 - 3<<<"$root" <<'PY'
import base64, os, subprocess, yaml

def check(good, name):
    print(("ok|" if good else "bad|") + name)

apps = {d["metadata"]["name"]: d for d in yaml.safe_load_all(os.fdopen(3)) if d and d["kind"] == "Application"}
for env in ("stage", "preview", "prod"):
    values = apps[f"trakrf-backend-{env}"]["spec"]["source"]["helm"]["values"]
    out = subprocess.run(["helm", "template", "t", "helm/trakrf-backend", "-f", "helm/trakrf-backend/values-gke.yaml", "-f", "-"],
                         input=values, capture_output=True, text=True, check=True).stdout
    docs = {(d["kind"], d["metadata"]["name"]): d for d in yaml.safe_load_all(out) if d}
    hosts = {r["match"].split("`")[1] for (k, _), d in docs.items() if k == "IngressRoute" for r in d["spec"]["routes"]}
    locked = {n for (k, n), d in docs.items() if k == "IngressRoute" and "options" in d["spec"]["tls"]}
    if env != "stage":
        check(not locked, f"{env}: no host asks for a client certificate")
        check(f"app.{env}.gke.trakrf.id" in hosts, f"{env}: keeps its direct host")
        continue
    check(hosts == {"stage.trakrf.id"}, "stage: stage.trakrf.id is the only way in")
    check(len(locked) == 1, "stage: that host asks for a client certificate")
    for n in locked:
        route = docs["IngressRoute", n]["spec"]
        check("stage.trakrf.id" in route["routes"][0]["match"], "stage: that host is stage.trakrf.id")
        auth = docs["TLSOption", route["tls"]["options"]["name"]]["spec"]["clientAuth"]
        check(auth["clientAuthType"] == "RequireAndVerifyClientCert", "stage: the certificate is required and verified")
        ca = docs["Secret", auth["secretNames"][0]]["data"]["ca.crt"]
        check(base64.b64decode(ca) == b"test-ca", "stage: it is checked against the CA passed in")
PY
)" || bad "origin certificate checks crashed"
  while IFS='|' read -r verdict name; do
    [ -n "$verdict" ] || continue
    if [ "$verdict" = ok ]; then ok "$name"; else bad "$name"; fi
  done <<<"$checks"
else
  bad "gke: root chart renders with a CA: $root"
fi
if helm template t argocd/root --set cluster=gke >/dev/null 2>&1; then
  bad "stage: renders without the CA, so the host would be open"
else
  ok "stage: refuses to render without the CA"
fi

echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
