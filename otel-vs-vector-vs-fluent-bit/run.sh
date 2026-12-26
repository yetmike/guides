#!/usr/bin/env bash
# OpenTelemetry Collector vs Vector vs Fluent Bit: one log agent at a time on sut-b, 1 CPU / 1 GiB each.
#   run.sh setup                       label nodes, ConfigMap from config/, apply manifests (no Argo app)
#   run.sh t1 <otelcol|vector|fluentbit> <round>   read + parse a 10M-line JSON file, null output: lines/s per core
#   run.sh t2 <agent> <round> [b]      10k lines/s into a file, HTTP output to a backend that never answers, T2_SECONDS
#                                      (default 600): memory under backpressure. "b" = the recommended limits (config/*-t2b.yaml)
#   run.sh campaign                    3 rounds of t1, then t2 and t2b, rotating order
#   run.sh stop | clean
# Counts come from each agent's own metrics (scraped every 5 s by the lab's benchmark job), CPU/memory from cAdvisor.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ns=benchmark
k() { kubectl -n "$ns" "$@"; }
log() { echo "$*" | tee -a "$here/runs.log"; }
VM=${VM:-http://localhost:18428}
cfg() { case $1 in otelcol) echo "--config=/etc/agent/otel$2.yaml" ;; vector) echo "--config /etc/agent/vector$2.yaml" ;; fluentbit) echo "-c /etc/agent/fluent-bit$2.yaml" ;; esac; }
count_q() { case $1 in
  otelcol) echo 'sum(otelcol_receiver_accepted_log_records_total{namespace="",pod=~"logs-otelcol-0"}) or sum({__name__=~"otelcol_receiver_accepted_log_records(_total)?",pod="logs-otelcol-0"})' ;;
  vector) echo 'sum(vector_component_sent_events_total{component_id="parse",pod="logs-vector-0"})' ;;
  fluentbit) echo 'sum(fluentbit_input_records_total{name="tail.0",pod="logs-fluentbit-0"})' ;; esac; }
vmq() { curl -s --max-time 20 "$VM/api/v1/query" --data-urlencode "query=$1" | python3 -c 'import json,sys; r=json.load(sys.stdin)["data"]["result"]; print(r[0]["value"][1] if r else 0)'; }

stop() { k scale sts logs-otelcol logs-vector logs-fluentbit --replicas=0 >/dev/null; k scale deploy logs-sink --replicas=0 >/dev/null
  k wait --for=delete pod -l bench=logs --timeout=180s >/dev/null 2>&1 || true; }

# $1 agent, $2 mode t1|t2, $3 config suffix ("" | -t2 | -t2b)
start() {
  args=$(cfg "$1" "$3" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().split()))')
  k patch sts "logs-$1" --type=json -p "[{\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/args\",\"value\":$args}]" >/dev/null
  k set env "sts/logs-$1" -c prefill MODE="$2" >/dev/null; k set env "sts/logs-$1" -c gen MODE="$2" >/dev/null
  k scale sts "logs-$1" --replicas=1 >/dev/null
  until k get pod "logs-$1-0" >/dev/null 2>&1; do sleep 2; done   # wait on a pod that does not exist yet fails at once
  k wait --for=condition=Ready "pod/logs-$1-0" --timeout=600s >/dev/null
}

t1() {
  a=$1 r=$2; stop; start "$a" t1 ""
  from=$(date -u +%FT%TZ); t0=$(date +%s)
  until [ "$(vmq "$(count_q "$a")" | cut -d. -f1)" -ge 10000000 ] || [ $(( $(date +%s) - t0 )) -gt 900 ]; do sleep 5; done
  to=$(date -u +%FT%TZ); n=$(vmq "$(count_q "$a")")
  log "t1 $a round$r: $from -> $to lines=$n restarts=$(k get pod "logs-$a-0" -o jsonpath='{.status.containerStatuses[?(@.name=="'"$a"'")].restartCount}')"
  stop
}

t2() {
  a=$1 r=$2 v=${3:-}; stop; k scale deploy logs-sink --replicas=1 >/dev/null; k rollout status deploy/logs-sink --timeout=300s >/dev/null
  start "$a" t2 "-t2$v"
  from=$(date -u +%FT%TZ); sleep "${T2_SECONDS:-600}"; to=$(date -u +%FT%TZ)
  st=$(k get pod "logs-$a-0" -o jsonpath='{range .status.containerStatuses[?(@.name=="'"$a"'")]}restarts={.restartCount} last={.lastState.terminated.reason}{end}')
  log "t2$v $a round$r: $from -> $to read=$(vmq "$(count_q "$a")") $st"
  stop
}

campaign() {
  # T1=0 skips the t1 rounds; SKIP="t2:vector:2 t2b:vector:2 ..." skips finished legs (after a restart)
  [ "${T1:-1}" = 0 ] || for r in 1 2 3; do
    case $r in 1) order="otelcol vector fluentbit" ;; 2) order="vector fluentbit otelcol" ;; 3) order="fluentbit otelcol vector" ;; esac
    for a in $order; do t1 "$a" "$r"; done
  done
  for r in 1 2 3; do
    case $r in 1) order="otelcol vector fluentbit" ;; 2) order="vector fluentbit otelcol" ;; 3) order="fluentbit otelcol vector" ;; esac
    for a in $order; do
      case " ${SKIP:-} " in *" t2:$a:$r "*) ;; *) t2 "$a" "$r" ;; esac
      case " ${SKIP:-} " in *" t2b:$a:$r "*) ;; *) t2 "$a" "$r" b ;; esac
    done
  done
  log "campaign done $(date -u +%FT%TZ)"
}

case "${1:-}" in
  setup)
    : "${SUT_NODE:?set SUT_NODE and CLIENT_NODE to two node names}" "${CLIENT_NODE:?}"
    kubectl label node "$SUT_NODE" bench-role=sut-b --overwrite >/dev/null
    kubectl label node "$CLIENT_NODE" bench-role=clients --overwrite >/dev/null
    kubectl get ns "$ns" >/dev/null 2>&1 || kubectl create ns "$ns"
    k create configmap logs-config --from-file="$here/config" --dry-run=client -o yaml | kubectl label --local -f - bench=logs -o yaml | k apply -f -
    kubectl apply -f "$here/manifests" ;;
  t1) t1 "$2" "$3" ;;
  t2) t2 "$2" "$3" "${4:-}" ;;
  campaign) campaign ;;
  stop) stop; echo stopped ;;
  clean) stop; k delete sts,deploy,svc,cm -l bench=logs --wait=true; echo cleaned ;;
  *) sed -n 2,11p "$0"; exit 1 ;;
esac
