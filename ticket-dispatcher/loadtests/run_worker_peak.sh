#!/usr/bin/env bash
# 仅单机隔离压测。独立网络、一次性数据库和配置，未开放外部目标选项。
set -euo pipefail
cd "$(dirname "$0")/.."
delay=${1:-250}
seconds=${2:-120}
[[ "$delay" =~ ^[0-9]+$ && "$seconds" =~ ^[0-9]+$ ]]
(( delay > 0 && delay <= 3000 && seconds >= 5 && seconds <= 300 ))
awk '/^MemAvailable:/{exit ($2 < 1800000)}' /proc/meminfo
work=$(mktemp -d /tmp/td-peak.XXXXXXXX)
echo "$work"
mkdir "$work/pg" "$work/config"
touch "$work/config/.ticket-dispatcher-loadtest"
cid=$(docker run --rm --pull=never --network none --memory=384m --memory-swap=384m --cpus=0.90 \
  -v "$work/pg:/var/run/postgresql" -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=worker_test \
  -d postgres:16-alpine -c listen_addresses='' -c shared_buffers=48MB -c work_mem=2MB)
trap 'docker stop -t 5 "$cid" >/dev/null || true' EXIT
for try in {1..50}; do
  if docker exec "$cid" sh -c 'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres -d worker_test' >/dev/null; then break; fi
  sleep .4
done
test -S "$work/pg/.s.PGSQL.5432"
pgpid=$(docker inspect -f '{{.State.Pid}}' "$cid")
systemd-run --quiet --wait --pipe --collect -p PrivateNetwork=yes -p "WorkingDirectory=$PWD" \
  -p "InaccessiblePaths=$PWD/config" -p Nice=8 -p CPUWeight=10 -p CPUQuota=230% \
  -p MemoryMax=1050M -p MemorySwapMax=0 -p LimitNOFILE=16384 -p RuntimeMaxSec=480 \
  /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 HOME="$work" \
  "$PWD/.venv/bin/python" -u -m loadtests.worker_peak "$work" "$delay" "$seconds" "$pgpid"
