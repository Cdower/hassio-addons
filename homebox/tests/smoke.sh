#!/usr/bin/env bash
# Starts the add-on image the way the Supervisor does and checks that Homebox
# works in it: the version is the one the Dockerfile pins, the pages are
# rewritten for the Home Assistant sidebar, and what is stored in /data
# survives the container being replaced, which is what an update does.
#
# Two containers stand in for a Home Assistant installation. One is the
# add-on. The other has the Supervisor's address, answers the few API calls
# the add-on makes at start-up, and proxies to the add-on as Ingress does. It
# runs the NGINX in the add-on's own image, so nothing else is downloaded.
#
#   tests/smoke.sh <image>
set -euo pipefail

image=${1:?usage: smoke.sh <image>}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
version=$(sed -n 's/^ARG HOMEBOX_VERSION="\([^"]*\)"$/\1/p' "${here}/../Dockerfile")

id="homebox-smoke-$$"
scratch=$(mktemp -d)

# Home Assistant's own add-on network. The add-on's NGINX lets Ingress
# requests in from the Supervisor's address only, so the addresses matter.
subnet=172.30.32.0/23
supervisor_ip=172.30.32.2
addon_ip=172.30.33.5
ingress_path=/api/hassio_ingress/smoke-test
direct="http://${addon_ip}:7745"
ingress="http://${supervisor_ip}${ingress_path}"

cleanup() {
    docker rm --force --volumes "${id}-addon" "${id}-supervisor" >/dev/null 2>&1 || true
    docker volume rm "${id}" >/dev/null 2>&1 || true
    docker network rm "${id}" >/dev/null 2>&1 || true
    rm -rf "${scratch}"
}
trap cleanup EXIT

fail() {
    echo "smoke: $*" >&2
    echo "--- add-on log ---" >&2
    docker logs "${id}-addon" >&2 2>&1 || true
    echo "--- stand-in Supervisor log ---" >&2
    docker logs "${id}-supervisor" >&2 2>&1 || true
    exit 1
}

# curl as the Supervisor, from the address Ingress requests come from.
request() {
    docker exec "${id}-supervisor" curl --silent --show-error --max-time 10 "$@"
}

start_addon() {
    docker run --detach --name "${id}-addon" \
        --network "${id}" --ip "${addon_ip}" \
        --env SUPERVISOR_TOKEN=smoke-test \
        --volume "${id}:/data" \
        "${image}" >/dev/null

    local deadline=$((SECONDS + 90))
    until request --fail --output /dev/null "${direct}/api/v1/status" 2>/dev/null; do
        if [[ "$(docker inspect --format '{{.State.Running}}' "${id}-addon")" != "true" ]]; then
            fail "the add-on stopped before Homebox answered"
        fi
        if ((SECONDS >= deadline)); then
            fail "Homebox did not answer within 90 seconds"
        fi
        sleep 1
    done
}

stop_addon() {
    docker stop --time 10 "${id}-addon" >/dev/null
    local code
    code=$(docker inspect --format '{{.State.ExitCode}}' "${id}-addon")
    [[ "${code}" == "0" ]] || fail "the add-on exited with ${code} when stopped"
}

cat > "${scratch}/nginx.conf" <<NGINX
daemon off;
error_log stderr;
pid /tmp/nginx.pid;
events {}
http {
    access_log off;
    map \$http_upgrade \$connection_upgrade { default upgrade; '' ''; }
    server {
        listen 80;
        default_type application/json;
        location = /addons/self/info {
            return 200 '{"result":"ok","data":{"name":"Homebox","slug":"homebox","ip_address":"${addon_ip}","ingress_port":1337}}';
        }
        location = /addons/self/options/config {
            return 200 '{"result":"ok","data":{"allow_registration":true,"auto_increment_asset_id":true,"max_upload_size":10,"smtp_host":"mail.example.com","ssl":false,"certfile":"fullchain.pem","keyfile":"privkey.pem"}}';
        }
        location ${ingress_path}/ {
            proxy_http_version 1.1;
            proxy_set_header Connection \$connection_upgrade;
            proxy_set_header Host \$http_host;
            proxy_set_header Upgrade \$http_upgrade;
            proxy_set_header X-Forwarded-For "\$http_x_forwarded_for, 172.30.32.1";
            proxy_set_header X-Ingress-Path ${ingress_path};
            proxy_pass http://${addon_ip}:1337/;
        }
        location / { return 200 '{"result":"ok","data":{}}'; }
    }
}
NGINX
chmod a+rx "${scratch}"
chmod a+r "${scratch}/nginx.conf"

docker network create --subnet "${subnet}" "${id}" >/dev/null
docker volume create "${id}" >/dev/null
docker run --detach --name "${id}-supervisor" \
    --network "${id}" --ip "${supervisor_ip}" --network-alias supervisor \
    --volume "${scratch}/nginx.conf:/smoke/nginx.conf:ro" \
    --entrypoint nginx "${image}" -c /smoke/nginx.conf >/dev/null
start_addon

# --- The version the Dockerfile asks for is the one that runs ----------------
running=$(request "${direct}/api/v1/status" | jq --raw-output '.build.version')
[[ "${running}" == "v${version}" ]] || fail "expected Homebox v${version}, got '${running}'"

# --- The sidebar -------------------------------------------------------------
page=$(request "${ingress}/")
for expected in \
    "SUB_PATH:\"${ingress_path}\"" \
    "baseURL:\"${ingress_path}/\"" \
    "src=\"${ingress_path}/_nuxt/"; do
    grep --quiet --fixed-strings "${expected}" <<<"${page}" \
        || fail "the page served through Ingress does not contain ${expected}"
done
script=$(grep --only-matching --extended-regexp "${ingress_path}/_nuxt/[^\"]+\.js" <<<"${page}" | head -n 1)
type=$(request --fail --output /dev/null --write-out '%{content_type}' "http://${supervisor_ip}${script}")
[[ "${type}" == *javascript* ]] || fail "${script} came back as '${type}', not as JavaScript"
request --head "${ingress}/" | grep --quiet --ignore-case '^x-frame-options: sameorigin' \
    || fail "Home Assistant could not show the page in its sidebar: no 'X-Frame-Options: SAMEORIGIN'"
code=$(docker exec "${id}-addon" curl --silent --output /dev/null \
    --write-out '%{http_code}' "http://${addon_ip}:1337/")
[[ "${code}" == "403" ]] || fail "the Ingress port answered ${code} to something other than Ingress"

# --- Options that are not set ------------------------------------------------
# Only smtp_host is. What is left out must not reach Homebox as the word "null".
# shellcheck disable=SC2016 # expanded in the container
if docker exec "${id}-addon" sh -c \
    'tr "\0" "\n" < "/proc/$(pidof homebox)/environ"' | grep '^HBOX_.*=null$'; then
    fail "Homebox was started with the word null for an option that is not set"
fi

# --- What is stored outlives the container ------------------------------------
password=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
json=(--fail --header 'Content-Type: application/json')
token() {
    request "${json[@]}" --data \
        "{\"username\":\"smoke@example.com\",\"password\":\"${password}\"}" \
        "${ingress}/api/v1/users/login" | jq --exit-status --raw-output '.token'
}

request "${json[@]}" --data \
    "{\"name\":\"Smoke\",\"email\":\"smoke@example.com\",\"password\":\"${password}\"}" \
    "${ingress}/api/v1/users/register" || fail "could not register an account"
auth=$(token) || fail "could not log in"
request "${json[@]}" --header "Authorization: ${auth}" --output /dev/null \
    --data '{"name":"kept across an update"}' "${ingress}/api/v1/tags" \
    || fail "could not create a tag"

# One person getting their password wrong must not lock out the others. Home
# Assistant adds the address of the person to what the browser sent, so a made
# up one in front of it must not count.
login_as() {
    request --output /dev/null --write-out '%{http_code}' \
        --header 'Content-Type: application/json' --header "X-Forwarded-For: $1" \
        --data "{\"username\":\"smoke@example.com\",\"password\":\"not-${password}\"}" \
        "${ingress}/api/v1/users/login"
}
for attempt in 1 2 3 4 5 6 7; do
    code=$(login_as "198.51.100.${attempt}, 192.0.2.66")
done
[[ "${code}" == "429" ]] || fail "seven wrong passwords in a row were answered with ${code}, not 429"
code=$(login_as 192.0.2.10)
[[ "${code}" != "429" ]] || fail "one person's wrong passwords locked out somebody else"

pepper=$(docker exec "${id}-addon" sha256sum /data/homebox/api_key_pepper)

stop_addon
docker rm "${id}-addon" >/dev/null
start_addon

auth=$(token) || fail "the account is gone after replacing the container"
request "${json[@]}" --header "Authorization: ${auth}" "${ingress}/api/v1/tags" \
    | jq --exit-status 'any(.[]; .name == "kept across an update")' >/dev/null \
    || fail "the tag is gone after replacing the container"
[[ "$(docker exec "${id}-addon" sha256sum /data/homebox/api_key_pepper)" == "${pepper}" ]] \
    || fail "the API key pepper changed, which invalidates every API key"
stop_addon

echo "smoke: ${image} runs Homebox ${running}, works through Ingress and keeps its data"
