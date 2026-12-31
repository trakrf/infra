#!/usr/bin/env bash
# Renders the root chart, then each env's child charts with the values the root
# chart hands them, and checks where the pods may run:
#   1. No prod pod selects or tolerates the spot node pool.
#   2. An env with nodePool set puts every pod there, and keeps the ARM toleration
#      (Helm replaces lists, so an override can silently drop it).
#   3. A database on that pool must name a storage class.
#      Checked on a made-up env with everything on, and on stage.
#   4. In terraform/gcp/gke.tf, nonprod has the taint, spot or not, and no untainted
#      pool is spot. Prod pods have no selector, so the taint is what keeps them off.
# Run: ./scripts/test-node-placement.sh   (needs helm and python3 + PyYAML)
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 - <<'PY'
import re, subprocess, sys, tempfile, yaml

ENV = """
envs:
  pooltest:
    dbHost: db.example.test
    mqttEnabled: true
    mqttIp: 192.0.2.1
    emailGuardEnabled: true
    environmentLabel: pooltest
    nodePool: nonprod
    dbCluster:
      enabled: true
      fullnameOverride: trakrf-db-pooltest
      namespace: trakrf-pooltest
      createRetainClass: false
      nodePool: nonprod
      storageClass: %s
      cluster: {enablePDB: false, resources: {limits: {memory: 1Gi}}}
"""
WANT = {"trakrf-backend-pooltest": 3, "trakrf-db-pooltest": 3, "trakrf-mosquitto-pooltest": 1,
        "trakrf-backend-stage": 2, "trakrf-db-stage": 3, "trakrf-mosquitto-stage": 1}
failed = False

def check(ok, msg):
    global failed
    failed |= not ok
    print("  ✅" if ok else "  ❌", msg)

def helm(chart, values, *extra):
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
        f.write(values); f.flush()
        return subprocess.run(["helm", "template", "t", chart, *extra, "-f", f.name], capture_output=True, text=True)

def root(storage_class):
    return helm("argocd/root", ENV % storage_class, "--set", "cluster=gke", "--set", "cnpgBackupBucket=b",
                "--set", "cnpgBackupsGcpServiceAccountEmail=a@example.test", "--set", "envs.prod.mqttIp=192.0.2.2",
                "--set", "envs.stage.mqttIp=192.0.2.3",
                "--set", "originPullCaPem=test-ca")

def placements(app):
    src = app["spec"]["source"]
    out = helm(src["path"], src["helm"]["values"], "-f", src["path"] + "/values-gke.yaml")
    if out.returncode:
        sys.exit(f"{app['metadata']['name']}: {out.stderr}")
    for d in filter(None, yaml.safe_load_all(out.stdout)):
        spec = d.get("spec", {})
        if d["kind"] == "Cluster":
            yield d, spec.get("affinity", {})
        elif d["kind"] == "CronJob":
            yield d, spec["jobTemplate"]["spec"]["template"]["spec"]
        elif d["kind"] in ("Deployment", "Job", "StatefulSet", "DaemonSet"):
            yield d, spec["template"]["spec"]

out = root("hyperdisk-balanced-retain")
if out.returncode:
    sys.exit(out.stderr)
apps = {d["metadata"]["name"]: d for d in yaml.safe_load_all(out.stdout) if d and d["kind"] == "Application"}

for name in ("trakrf-backend-prod", "trakrf-db-prod", "trakrf-mosquitto-prod"):
    pods = list(placements(apps[name]))
    # A toleration with no key, or an empty one, tolerates every taint.
    bad = [d["kind"] for d, p in pods if "workload" in p.get("nodeSelector", {})
           or any(t.get("key") in (None, "", "workload") for t in p.get("tolerations", []))]
    check(pods and not bad, f"{name}: no pod may run on the spot pool {bad or ''}")

for name, count in WANT.items():
    pods = list(placements(apps[name]))
    good = [d for d, p in pods if p.get("nodeSelector") == {"workload": "nonprod"}
            and {(t.get("key"), t.get("value"), t.get("effect")) for t in p.get("tolerations", [])} == {
                ("kubernetes.io/arch", "arm64", "NoSchedule"), ("workload", "nonprod", "NoSchedule")}]
    check(len(good) == len(pods) == count, f"{name}: {len(good)} of {len(pods)} pods placed on nonprod (want {count})")

# Stage's node pool and storage class exist only on GKE.
for cluster in ("aks", "eks"):
    r = subprocess.run(["helm", "template", "t", "argocd/root", "--set", f"cluster={cluster}"], capture_output=True, text=True)
    names = {d["metadata"]["name"] for d in yaml.safe_load_all(r.stdout) if d and d["kind"] == "Application"}
    check({"trakrf-backend-prod", "trakrf-db-prod"} <= names and not any(n.endswith("-stage") for n in names),
          f"{cluster}: renders prod but not stage {r.stderr}")

# Only prod's APP_ENV gives prod's signup, limits and logging.
for name in ("trakrf-backend-prod", "trakrf-backend-stage"):
    env = yaml.safe_load(apps[name]["spec"]["source"]["helm"]["values"])["config"]["appEnv"]
    check(env == "prod", f"{name}: APP_ENV is prod (got {env})")

# An empty database needs app.obfuscation_key before its first migration, or that
# migration fails and leaves the ledger dirty.
initdb = {n: next(d for d, _ in placements(apps[n]) if d["kind"] == "Cluster")["spec"]["bootstrap"]["initdb"]
          for n in ("trakrf-db-stage", "trakrf-db-prod")}
check(initdb["trakrf-db-stage"].get("postInitApplicationSQLRefs") == {"secretRefs": [{"name": "trakrf-db-init", "key": "init.sql"}]},
      "trakrf-db-stage: runs the init Secret's SQL when the database is created")
check("postInitApplicationSQLRefs" not in initdb["trakrf-db-prod"], "trakrf-db-prod: bootstrap unchanged")

db = next(d for d, _ in placements(apps["trakrf-db-pooltest"]) if d["kind"] == "Cluster")["spec"]
check(db["storage"]["storageClass"] == "hyperdisk-balanced-retain", "database uses the env's storage class")
check(db.get("enablePDB") is False and db.get("resources") == {"limits": {"memory": "1Gi"}}, "database takes the env's cluster settings")
check("dbCluster.storageClass must be set" in root('""').stderr, "nodePool without storageClass refuses to render")

pools = dict(re.findall(r'^resource "google_container_node_pool" "(\w+)" \{\n(.*?)^\}', open("terraform/gcp/gke.tf").read(), re.M | re.S))
TAINT = r'^\s*taint \{\s*key\s*=\s*"workload"\s*value\s*=\s*"%s"\s*effect\s*=\s*"NO_SCHEDULE"\s*\}'
untainted = {name: body for name, body in pools.items() if not re.search(TAINT % name, body, re.M)}
check("nonprod" in pools and "nonprod" not in untainted, "the nonprod pool is tainted")
# Anything but a literal false counts as spot, a variable included.
bad = [name for name, body in untainted.items() if re.search(r"^\s*(spot|preemptible)\s*=\s*(?!false\b)\S", body, re.M)]
check(not bad, f"no untainted pool is spot {bad or ''}")
sys.exit(failed)
PY
