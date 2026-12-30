#!/bin/sh
# Acceptance check on a real phone running the app. Prints one line per check, exits 1 if any fails.
# Usage: tests/e2e.sh   (BLEADB overrides the bleadb program, PORT the local TCP port: any by default)
set -u
bleadb=${BLEADB:-bleadb}
port=${PORT:-0}
dir=$(mktemp -d)
pid=
trap '[ -z "$pid" ] || kill "$pid"; rm -rf "$dir"' EXIT
failed=0
check() { # NAME EXPECTED ACTUAL
    if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected '$2', got '$3'"; failed=1; fi
}

check "runs as the shell user" 2000 "$($bleadb shell --port "$port" id -u)"
$bleadb shell --port "$port" exit 7
check "exit status comes back" 7 $?

$bleadb tunnel --port "$port" >"$dir/tunnel" &
pid=$!
i=0
while [ ! -s "$dir/tunnel" ] && [ $i -lt 20 ]; do sleep 1; i=$((i + 1)); done
serial=$(sed 's/^adb connect //' "$dir/tunnel")
adb connect "$serial" >/dev/null
head -c 200000 /dev/urandom >"$dir/sent"
start=$(date +%s%N)
adb -s "$serial" push "$dir/sent" /data/local/tmp/bleadb-e2e >/dev/null
adb -s "$serial" pull /data/local/tmp/bleadb-e2e "$dir/received" >/dev/null
elapsed=$((($(date +%s%N) - start) / 1000000))
adb -s "$serial" shell rm /data/local/tmp/bleadb-e2e
adb disconnect "$serial" >/dev/null
check "200 kB survive push and pull (${elapsed} ms)" \
    "$(sha256sum <"$dir/sent")" "$(sha256sum <"$dir/received")"
exit $failed
