#!/usr/bin/env bash
# Prometheus vs VictoriaMetrics vs Mimir: same series, same writer, same budget, one contender at a time.
#   run.sh setup                    label nodes, apply manifests + querier ConfigMap (no Argo app)
#   run.sh series                   start the 10 avalanche pods (500k active series)
#   run.sh leg <prometheus|victoriametrics|mimir> <round>   fresh contender, ingest INGEST s, query QUERY s, disk
#   run.sh campaign                 3 rounds, rotating order
#   run.sh stop | clean             scale to 0 | delete every bench=tsdb object
# Writer: one Prometheus agent (clients node) scrapes avalanche every 15 s and remote-writes to the contender.
# Contenders: 2 CPU / 3 GiB Guaranteed on sut-b, data on a fresh emptyDir. Boundaries + results go to runs.log (UTC).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ns=benchmark
k() { kubectl -n "$ns" "$@"; }
log() { echo "$*" | tee -a "$here/runs.log"; }
INGEST=${INGEST:-1500}; QUERY=${QUERY:-240}

url() { case $1 in prometheus) echo "http://tsdb-prometheus.$ns.svc.cluster.local:9090/api/v1/write" ;;
  victoriametrics) echo "http://tsdb-victoriametrics.$ns.svc.cluster.local:8428/api/v1/write" ;;
  mimir) echo "http://tsdb-mimir.$ns.svc.cluster.local:9009/api/v1/push" ;; esac; }
qbase() { case $1 in prometheus) echo "http://tsdb-prometheus.$ns.svc.cluster.local:9090" ;;
  victoriametrics) echo "http://tsdb-victoriametrics.$ns.svc.cluster.local:8428" ;;
  mimir) echo "http://tsdb-mimir.$ns.svc.cluster.local:9009/prometheus" ;; esac; }
ready_path() { case $1 in prometheus) echo "/-/ready" ;; victoriametrics) echo "/health" ;; mimir) echo "/ready" ;; esac; }
port() { case $1 in prometheus) echo 9090 ;; victoriametrics) echo 8428 ;; mimir) echo 9009 ;; esac; }

stop() {
  k scale sts tsdb-prometheus tsdb-victoriametrics tsdb-mimir --replicas=0 >/dev/null
  k scale deploy tsdb-agent --replicas=0 >/dev/null
  k delete job -l bench=tsdb --ignore-not-found >/dev/null
  k wait --for=delete pod -l 'app in (tsdb-prometheus,tsdb-victoriametrics,tsdb-mimir,tsdb-agent)' --timeout=180s >/dev/null 2>&1 || true
}
# run a command in the contender pod's busybox sidecar
sx() { k exec "tsdb-$1-0" -c du -- sh -c "$2"; }

leg() {
  db=$1 r=$2
  stop
  k scale sts "tsdb-$db" --replicas=1 >/dev/null
  k wait --for=condition=Ready "pod/tsdb-$db-0" --timeout=300s >/dev/null 2>&1 || k wait --for=condition=Ready "pod/tsdb-$db-0" --timeout=300s >/dev/null
  until sx "$db" "wget -qO- http://localhost:$(port "$db")$(ready_path "$db") >/dev/null 2>&1"; do sleep 3; done
  k get cm tsdb-agent -o json | sed -E "s#url: http://[^ ]+(write|push)#url: $(url "$db")#" | k apply -f - >/dev/null
  k scale deploy tsdb-agent --replicas=1 >/dev/null
  k rollout status deploy/tsdb-agent --timeout=300s >/dev/null
  from=$(date -u +%FT%TZ); sleep "$INGEST"; mid=$(date -u +%FT%TZ)
  agent=$(k get pod -l app=tsdb-agent -o name | head -1)
  pend=$(k exec "$agent" -- wget -qO- localhost:9090/metrics | grep -E '^prometheus_remote_storage_(samples_failed_total|samples_pending|samples_total|highest_timestamp_in_seconds|queue_highest_sent_timestamp_seconds)' | awk '{printf "%s=%s ", $1, $2}' | sed -E 's/\{[^}]*\}//g')
  log "agent $db round$r $mid: $pend"
  log "disk $db round$r ingest-end: $(sx "$db" 'du -sb /data | cut -f1')"
  # query phase (ingest keeps running)
  k delete job tsdb-querier --ignore-not-found >/dev/null
  k create job tsdb-querier --image=python:3.13-alpine --dry-run=client -o json -- python /q/querier.py "$(qbase "$db")" "$QUERY" 4 |
    python3 -c 'import json,sys; j=json.load(sys.stdin); j["metadata"]["labels"]={"bench":"tsdb"}; s=j["spec"]["template"]["spec"]; s["nodeSelector"]={"bench-role":"clients"}; s["volumes"]=[{"name":"q","configMap":{"name":"tsdb-querier"}}]; c=s["containers"][0]; c["volumeMounts"]=[{"name":"q","mountPath":"/q"}]; c["resources"]={"requests":{"cpu":"1","memory":"256Mi"},"limits":{"cpu":"1","memory":"256Mi"}}; j["spec"]["backoffLimit"]=0; print(json.dumps(j))' | k apply -f - >/dev/null
  k wait --for=condition=complete job/tsdb-querier --timeout=$((QUERY + 300))s >/dev/null || true
  qf=$(date -u +%FT%TZ)
  log "query $db round$r $qf: $(k logs job/tsdb-querier | grep '^RESULT' | cut -c8-)"
  # compressed size: let each one write its own long-term format
  case $db in
    prometheus) sx "$db" "wget -qO- --post-data='' http://localhost:9090/api/v1/admin/tsdb/snapshot >/dev/null" || log "snapshot failed $db round$r"; sleep 5
      log "disk $db round$r compressed(snapshot of head): $(sx "$db" 'du -sb /data/snapshots | cut -f1')" ;;
    victoriametrics) sx "$db" "wget -qO- --post-data='' http://localhost:8428/internal/force_flush >/dev/null" || log "force_flush failed $db round$r"; sleep 20
      log "disk $db round$r compressed(after force_flush): $(sx "$db" 'du -sb /data | cut -f1')" ;;
    mimir) sx "$db" "wget -qO- --post-data='' http://localhost:9009/ingester/flush >/dev/null" || log "flush failed $db round$r"; sleep 90
      log "disk $db round$r compressed(blocks after /ingester/flush): $(sx "$db" 'du -sb /data/blocks | cut -f1')" ;;
  esac
  to=$(date -u +%FT%TZ)
  log "$db round$r: $from -> $to (ingest end $mid, query end $qf)"
  stop
}

campaign() {
  # SKIP="db:round ..." skips legs that already finished (after a restart)
  for r in 1 2 3; do
    case $r in 1) order="prometheus victoriametrics mimir" ;; 2) order="victoriametrics mimir prometheus" ;; 3) order="mimir prometheus victoriametrics" ;; esac
    for db in $order; do case " ${SKIP:-} " in *" $db:$r "*) continue ;; esac; leg "$db" "$r"; done
  done
  log "campaign done $(date -u +%FT%TZ)"
}

case "${1:-}" in
  setup)
    : "${SERIES_NODE:?set SERIES_NODE, SUT_NODE and CLIENT_NODE to three node names}" "${SUT_NODE:?}" "${CLIENT_NODE:?}"
    kubectl label node "$SERIES_NODE" bench-role=sut-a --overwrite >/dev/null
    kubectl label node "$SUT_NODE" bench-role=sut-b --overwrite >/dev/null
    kubectl label node "$CLIENT_NODE" bench-role=clients --overwrite >/dev/null
    kubectl get ns "$ns" >/dev/null 2>&1 || kubectl create ns "$ns"
    kubectl apply -f "$here/manifests"
    k create configmap tsdb-querier --from-file="$here/querier.py" --dry-run=client -o yaml | kubectl label --local -f - bench=tsdb -o yaml | k apply -f - ;;
  series) k scale sts tsdb-avalanche --replicas=10 >/dev/null; k rollout status sts/tsdb-avalanche --timeout=300s ;;
  leg) leg "$2" "$3" ;;
  campaign) campaign ;;
  stop) stop; echo stopped ;;
  clean) stop; k delete sts,deploy,svc,cm,job -l bench=tsdb --wait=true; echo cleaned ;;
  *) sed -n 2,9p "$0"; exit 1 ;;
esac
