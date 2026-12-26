#!/bin/sh
# gen.sh FILE LINES : write LINES JSON log lines (~230 B each, deterministic) to FILE
awk -v n="$2" 'BEGIN { srand(42); split("info info info warn error debug", lv, " "); split("checkout cart search auth payments", sv, " ");
  for (i = 0; i < n; i++) { printf "{\"ts\":\"2026-12-24T22:%02d:%02d.%03dZ\",\"level\":\"%s\",\"service\":\"%s\",\"trace_id\":\"%08x%08x%08x%08x\",\"msg\":\"request served\",\"status\":%d,\"latency_ms\":%d,\"path\":\"/api/v1/items/%d\",\"user\":\"u-%05d\"}\n",
    (i/60000)%60, (i/1000)%60, i%1000, lv[1+int(rand()*6)], sv[1+int(rand()*5)], rand()*4294967295, rand()*4294967295, rand()*4294967295, rand()*4294967295, (rand()<0.95?200:500), int(rand()*250), int(rand()*100000), int(rand()*99999) } }' > "$1"
