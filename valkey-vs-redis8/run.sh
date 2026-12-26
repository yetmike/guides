#!/usr/bin/env bash
# Valkey vs Redis 8 (same loadgen and workload as redis-vs-dragonfly).
#   run.sh setup                      label nodes, apply manifests (no Argo app)
#   run.sh leg <redis|valkey> <t1|t3> <round>   one ramp, contender alone
#   run.sh campaign                   3 rounds of t1 + t3, alternating order, then mem
#   run.sh mem <redis|valkey> <rep>   DEBUG POPULATE 1M keys (64 B and 512 B), INFO memory
#   run.sh stop | clean               scale to 0 | delete every bench=valkey-vs-redis8 object
# t1 = 1 CPU, single thread. t3 = io-threads 3, 2850m (as test3 in redis-vs-dragonfly).
# Workload: SET key <512 B> EX 20 then GET, 100k keys, PIPELINE=16, 256 conns,
# open-loop ramp +8000 it/s every 30 s. Boundaries go to runs.log (UTC).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ns=benchmark
k() { kubectl -n "$ns" "$@"; }
log() { echo "$*" | tee -a "$here/runs.log"; }
base='"--save","","--appendonly","no","--maxmemory","512mb","--maxmemory-policy","allkeys-lru"'

stop() { k scale sts vr-redis vr-valkey --replicas=0 >/dev/null; k scale deploy vr-loadgen --replicas=0 >/dev/null
  k wait --for=delete pod -l bench=valkey-vs-redis8 --timeout=120s >/dev/null 2>&1 || true; }

# $1 db, $2 args json, $3 cpu, $4 mem
contender() {
  k patch sts "vr-$1" --type=json -p "[
    {\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/args\",\"value\":[$2]},
    {\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/resources\",\"value\":{\"requests\":{\"cpu\":\"$3\",\"memory\":\"$4\"},\"limits\":{\"cpu\":\"$3\",\"memory\":\"$4\"}}}]" >/dev/null
  k scale sts "vr-$1" --replicas=1 >/dev/null
  k rollout status "sts/vr-$1" --timeout=300s >/dev/null
  k wait --for=condition=Ready "pod/vr-$1-0" --timeout=300s >/dev/null
}

leg() {
  db=$1 t=$2 r=$3
  stop
  case $t in
    t1) contender "$db" "$base" 1 768Mi; start=10000; dur=${T1_SECONDS:-630} ;;
    t3) contender "$db" "\"--io-threads\",\"3\",$base" 2850m 768Mi; start=20000; dur=${T3_SECONDS:-900} ;;
  esac
  k exec "vr-$db-0" -- sh -c 'cli=$(command -v valkey-cli || command -v redis-cli); $cli INFO server | grep -E "^(redis_version|valkey_version|server_name)"' | tr -d '\r' | tr '\n' ' ' >>"$here/versions.log"; echo >>"$here/versions.log"
  k set env deploy/vr-loadgen DB="$db" ADDRS="vr-$db-0.vr-$db.$ns.svc.cluster.local:6379" PIPELINE=16 \
    RATE_START="$start" RATE_STEP=8000 RATE_MAX=6400000 WORKERS=256 STEP_SECONDS=30 >/dev/null
  k scale deploy vr-loadgen --replicas=1 >/dev/null
  k rollout status deploy/vr-loadgen --timeout=300s >/dev/null
  from=$(date -u +%FT%TZ); sleep "$dur"; to=$(date -u +%FT%TZ)
  k scale deploy vr-loadgen --replicas=0 >/dev/null
  log "$db $t p16 run$r: $from -> $to"
  stop
}

mem() {
  db=$1 rep=$2
  for size in 64 512; do
    stop
    contender "$db" '"--save","","--appendonly","no","--enable-debug-command","local"' 1 2Gi
    out=$(k exec "vr-$db-0" -- sh -c "cli=\$(command -v valkey-cli || command -v redis-cli)
      \$cli DEBUG POPULATE 1000000 key $size >/dev/null; sleep 2
      echo keys=\$(\$cli DBSIZE); \$cli INFO memory | grep -E '^(used_memory|used_memory_rss|used_memory_dataset|mem_allocator):'" | tr -d '\r' | tr '\n' ' ')
    log "mem $db size=$size rep$rep $(date -u +%FT%TZ): $out"
  done
  stop
}

campaign() {
  for r in 1 2 3; do
    if [ $((r % 2)) -eq 1 ]; then order="redis valkey"; else order="valkey redis"; fi
    for t in t1 t3; do for db in $order; do leg "$db" "$t" "$r"; done; done
  done
  for rep in 1 2 3; do mem redis "$rep"; mem valkey "$rep"; done
  log "campaign done $(date -u +%FT%TZ)"
}

case "${1:-}" in
  setup)
    : "${SUT_NODE:?set SUT_NODE and CLIENT_NODE to two node names}" "${CLIENT_NODE:?}"
    kubectl label node "$SUT_NODE" bench-role=sut-b --overwrite >/dev/null
    kubectl label node "$CLIENT_NODE" bench-role=clients --overwrite >/dev/null
    kubectl get ns benchmark >/dev/null 2>&1 || kubectl create ns benchmark
    : "${LOADGEN_IMAGE:?build ../redis-vs-dragonfly/loadgen and set LOADGEN_IMAGE}"
    for f in "$here"/manifests/*.yaml; do sed "s#\${LOADGEN_IMAGE}#$LOADGEN_IMAGE#" "$f"; echo ---; done | kubectl apply -f - ;;
  leg) leg "$2" "$3" "$4" ;;
  mem) mem "$2" "$3" ;;
  campaign) campaign ;;
  stop) stop; echo stopped ;;
  clean) k delete sts,deploy,svc -l bench=valkey-vs-redis8 --wait=true; echo cleaned ;;
  *) sed -n 2,10p "$0"; exit 1 ;;
esac
