#!/usr/bin/env bash
set -euo pipefail

lab=$(mktemp -d /tmp/n3w-r903-status.XXXXXX)
chmod 0755 "$lab"
code="$GITHUB_WORKSPACE/tests/tools/r9_03_candidate"
namespace=n3w-r903-browser
ip_link=n3w-r903-host
client_link=n3w-r903-user
status_unit=n3w-r903-status.service

cleanup() {
  sudo systemctl stop n3w-r903-proxy.service "$status_unit" n3w-r903-ipc.service \
    n3w-r903-lab-manager.service n3w-r903-lab-homeassistant.service n3w-r903-lab-broker.service || true
  sudo ip netns del "$namespace" || true
  sudo ip link del "$ip_link" || true
  sudo rm -rf -- "$lab"
}
trap cleanup EXIT

mkdir "$lab/ipc" "$lab/ipc/state" "$lab/frozen"
chmod 0755 "$lab/ipc"
chmod 0700 "$lab/ipc/state"
sudo chown root:root "$lab/ipc" "$lab/ipc/state"
cd "$lab"
if ! gh api "repos/$GITHUB_REPOSITORY/actions/artifacts/15860198124/zip" > updater.zip 2> download-error; then
  sed -E 's@https://([^/]+)/[^" ]+@https://\1/[redacted]@g' download-error >&2
  exit 1
fi
printf '%s  %s\n' 1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce updater.zip | sha256sum --check
unzip -p updater.zip recovery.zip > recovery.zip
unzip -q recovery.zip ha-recovery.pyz -d frozen
printf '%s  %s\n' 3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05 frozen/ha-recovery.pyz | sha256sum --check

python -m venv "$lab/venv"
"$lab/venv/bin/pip" install "$GITHUB_WORKSPACE/host/greenhouse-manager"
lab_password=$(openssl rand -hex 18)
echo "::add-mask::$lab_password"
(umask 077; printf '%s\n' "$lab_password" > password)
(umask 077; printf 'machine 192.0.2.201 login status-reader password %s\n' "$lab_password" > netrc)
unset lab_password
openssl req -new -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 \
  -subj '/CN=R9-03 status lab' -addext 'subjectAltName=IP:192.0.2.201' -keyout cert.key -out cert.pem
sudo ip netns add "$namespace"
sudo ip link add "$ip_link" type veth peer name "$client_link"
sudo ip link set "$client_link" netns "$namespace"
sudo ip addr add 192.0.2.201/30 dev "$ip_link"
sudo ip link set "$ip_link" up
sudo ip netns exec "$namespace" ip addr add 192.0.2.202/30 dev "$client_link"
sudo ip netns exec "$namespace" ip link set "$client_link" up
sudo ip netns exec "$namespace" ip link set lo up

for component in manager homeassistant broker; do
  sudo systemd-run --unit "n3w-r903-lab-$component" /usr/bin/sleep 300
done
start_ipc() {
  sudo rm -f -- "$lab/ipc/status.sock"
  sudo systemd-run --unit n3w-r903-ipc --collect \
    --setenv="PYTHONPATH=$lab/frozen/ha-recovery.pyz" "$lab/venv/bin/python" "$code/status_fixture.py" "$lab/ipc"
}
start_ipc
sudo systemd-run --unit "${status_unit%.service}" \
  --property NoNewPrivileges=yes --property Restart=on-failure --property RestartSec=1s \
  /usr/bin/setpriv --reuid=999 --regid=999 --clear-groups "$lab/venv/bin/greenhouse-t1-ota-status" --port 18765 --socket "$lab/ipc/status.sock"
sudo systemd-run --unit n3w-r903-proxy --property "User=$(id -u)" --property "Group=$(id -g)" \
  "$lab/venv/bin/python" "$code/trusted_status_proxy.py" "$lab"

client() {
  sudo ip netns exec "$namespace" runuser -u "$(id -un)" -- \
    curl --noproxy '*' --silent --show-error --max-time 4 --cacert "$lab/cert.pem" "$@"
}
url=https://192.0.2.201:18443/
request() {
  client --netrc-file "$lab/netrc" -o "$lab/read.html" -w '%{http_code}' "$url"
}
wait_status() {
  for _ in {1..40}; do
    if [[ "$(request 2>/dev/null)" == "$1" ]]; then return 0; fi
    sleep 0.25
  done
  sudo systemctl status "$status_unit" n3w-r903-ipc.service n3w-r903-proxy.service --no-pager || true
  sudo journalctl -u n3w-r903-ipc.service -u "$status_unit" --no-pager -n 24 || true
  return 1
}

wait_status 200
test "$(client -o /dev/null -w '%{http_code}' "$url")" = 401
test "$(client --netrc-file "$lab/netrc" -X POST -o /dev/null -w '%{http_code}' "$url")" = 405
test "$(client --netrc-file "$lab/netrc" -o /dev/null -w '%{http_code}' "${url}control")" = 404
test "$(client --netrc-file "$lab/netrc" -H 'Host: unrelated.invalid' -o /dev/null -w '%{http_code}' "$url")" = 400
grep -q '系统更新状态' "$lab/read.html"
grep -q '服务正在运行' "$lab/read.html"
pid=$(systemctl show --property MainPID --value "$status_unit")
test "$pid" -gt 1
sudo systemctl stop n3w-r903-lab-manager n3w-r903-lab-homeassistant n3w-r903-lab-broker
wait_status 200
grep -q '服务暂不可用' "$lab/read.html"
test "$(systemctl show --property MainPID --value "$status_unit")" = "$pid"
sudo systemctl stop n3w-r903-ipc.service
wait_status 503
grep -q '状态不可用' "$lab/read.html"
test "$(systemctl show --property MainPID --value "$status_unit")" = "$pid"
start_ipc
wait_status 200
test "$(systemctl show --property MainPID --value "$status_unit")" = "$pid"
sudo systemctl kill -s SIGKILL "$status_unit"
for _ in {1..40}; do
  fresh_pid=$(systemctl show --property MainPID --value "$status_unit")
  if [[ "$fresh_pid" -gt 1 && "$fresh_pid" != "$pid" ]]; then break; fi
  sleep 0.25
done
test "$fresh_pid" -gt 1
test "$fresh_pid" != "$pid"
wait_status 200
echo 'R9_03_STATUS_LAB=PASS HTTPS=200 AUTH_REQUIRED=401 POST=405 ROUTE=404 INVALID_HOST=400 PEER_OUTAGE=200 IPC_OUTAGE=503 IPC_RETURN=200 SYSTEMD_RESTART=200'
