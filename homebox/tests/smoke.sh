#!/usr/bin/env bash
# Starts the add-on image the way the Supervisor does and checks that Homebox
# works in it: the version is the one the Dockerfile pins, the pages are
# rewritten for the Home Assistant sidebar, people signed in to Home Assistant
# are signed in to Homebox as themselves and only there, and what is stored in
# /data survives the container being replaced, which is what an update does.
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

# The add-on reads its options when it starts.
set_options() {
    jq --null-input --compact-output --argjson sign_in "$1" '{result: "ok", data: {
        home_assistant_sign_in: $sign_in, allow_registration: true,
        auto_increment_asset_id: true, max_upload_size: 10,
        smtp_host: "mail.example.com", ssl: false,
        certfile: "fullchain.pem", keyfile: "privkey.pem"}}' \
        > "${scratch}/options.json"
}
set_supervisor() {
    jq --null-input --compact-output --arg version "$1" \
        '{result: "ok", data: {supervisor: $version}}' > "${scratch}/info.json"
}
set_options true
set_supervisor 2026.10.4

alice_id=a11ce000000000000000000000000000
bob_id=b0b00000000000000000000000000000
carol_id=ca401000000000000000000000000000

# A cookie says who is signed in to Home Assistant. Without it nobody is, and
# the Supervisor names nobody.
cat > "${scratch}/nginx.conf" <<NGINX
daemon off;
error_log stderr;
pid /tmp/nginx.pid;
events {}
http {
    access_log off;
    map \$http_upgrade \$connection_upgrade { default upgrade; '' ''; }
    map \$cookie_ha_user \$user_id { alice ${alice_id}; bob ${bob_id}; carol ${carol_id}; }
    map \$cookie_ha_user \$user_display_name { alice "Alice Example"; bob "Bob Example"; carol "Carol Example"; }
    map \$cookie_ha_user \$user_groups { alice system-users; bob system-admin; carol system-users; }
    server {
        listen 80;
        default_type application/json;
        location = /addons/self/info {
            return 200 '{"result":"ok","data":{"name":"Homebox","slug":"homebox","ip_address":"${addon_ip}","ingress_port":1337}}';
        }
        location = /addons/self/options/config {
            alias /smoke/options.json;
        }
        location = /info { alias /smoke/info.json; }
        location ${ingress_path}/ {
            proxy_http_version 1.1;
            proxy_set_header Connection \$connection_upgrade;
            proxy_set_header Host \$http_host;
            proxy_set_header Upgrade \$http_upgrade;
            proxy_set_header X-Forwarded-For "\$http_x_forwarded_for, 172.30.32.1";
            proxy_set_header X-Ingress-Path ${ingress_path};
            proxy_set_header X-Remote-User-Id \$user_id;
            proxy_set_header X-Remote-User-Name \$cookie_ha_user;
            proxy_set_header X-Remote-User-Display-Name \$user_display_name;
            proxy_set_header X-Remote-User-Groups \$user_groups;
            proxy_pass http://${addon_ip}:1337/;
        }
        location / { return 200 '{"result":"ok","data":{}}'; }
    }
}
NGINX
chmod a+rx "${scratch}"
chmod a+r "${scratch}"/*

docker network create --subnet "${subnet}" "${id}" >/dev/null
docker volume create "${id}" >/dev/null
docker run --detach --name "${id}-supervisor" \
    --network "${id}" --ip "${supervisor_ip}" --network-alias supervisor \
    --volume "${scratch}:/smoke:ro" \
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
headers=$(request --head "${ingress}/")
grep --quiet --ignore-case '^x-frame-options: sameorigin' <<<"${headers}" \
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

password=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
json=(--fail --header 'Content-Type: application/json')

# --- Signing in through Home Assistant ---------------------------------------
provider='users/login?provider=homeassistant'
sign_in() {
    request "${json[@]}" --cookie "ha_user=$1" --data '{}' "${ingress}/api/v1/${provider}" \
        | jq --exit-status --raw-output '.token'
}
# What a request is answered with: status <curl arguments>
status() { request --output /dev/null --write-out '%{http_code}' "$@"; }
# The same for asking to be signed in: try_sign_in <base URL> [curl arguments]
try_sign_in() {
    status --header 'Content-Type: application/json' --data '{}' "${@:2}" "$1/api/v1/${provider}"
}
# What a session is worth: session <token> <user in the sidebar, or - for direct>
session() {
    local base="${ingress}"
    [[ "$2" != "-" ]] || base="${direct}"
    status --cookie "ha_user=$2" --header "Authorization: $1" "${base}/api/v1/users/self"
}
expect() { [[ "$2" == "$3" ]] || fail "$1: expected $2, got $3"; }

alice=$(sign_in alice) || fail "could not sign in as a Home Assistant user"
bob=$(sign_in bob) || fail "could not sign in as a second Home Assistant user"
request --fail --cookie ha_user=bob --header "Authorization: ${bob}" \
    "${ingress}/api/v1/groups/members" \
    | jq --exit-status '[.[].name] | sort == ["Alice Example", "Bob Example"]' >/dev/null \
    || fail "the Home Assistant users do not share one inventory"

expect "somebody's own session in the sidebar" 200 "$(session "${alice}" alice)"
expect "a session after somebody else signed in to Home Assistant" 401 "$(session "${alice}" bob)"
expect "a Home Assistant session with direct access" 401 "$(session "${alice}" -)"
expect "signing in when Home Assistant names nobody" 401 "$(try_sign_in "${ingress}")"
expect "claiming to be somebody with direct access" 401 \
    "$(try_sign_in "${direct}" --header "X-Remote-User-Id: ${alice_id}")"
# Supervisors before 2026.10.3 let a second header through next to their own.
expect "claiming to be somebody else through Ingress" 401 \
    "$(try_sign_in "http://${addon_ip}:1337" --header "X-Remote-User-Id: ${alice_id}" \
        --header "x-remote-user-id: ${bob_id}")"

# Bob sets a password, which is how an account outlives the setting.
request "${json[@]}" --request PUT --cookie ha_user=bob --header "Authorization: ${bob}" \
    --data "{\"current\":\"\",\"new\":\"${password}\"}" \
    "${ingress}/api/v1/users/self/change-password" || fail "could not set a first password"
expect "a Home Assistant session with direct access, on an account with a password" 401 \
    "$(session "${bob}" -)"
expect "the same session in the sidebar" 200 "$(session "${bob}" bob)"

# Somebody removed from the inventory gets the login page, not a page on which
# everything is forbidden.
carol=$(sign_in carol) || fail "could not sign in as a third Home Assistant user"
carol_account=$(request "${json[@]}" --cookie ha_user=carol --header "Authorization: ${carol}" \
    "${ingress}/api/v1/users/self" | jq --exit-status --raw-output '.item.id') \
    || fail "could not look up the third Home Assistant user"
expect "removing somebody from the inventory" 204 \
    "$(status --request DELETE --cookie ha_user=bob --header "Authorization: ${bob}" \
        "${ingress}/api/v1/groups/members/${carol_account}")"
expect "the session of somebody removed from the inventory" 401 "$(session "${carol}" carol)"
expect "signing in after being removed from the inventory" 401 \
    "$(try_sign_in "${ingress}" --cookie ha_user=carol)"

# Homebox lets nobody delete their only inventory, so Bob gets a second one.
as_bob=(--cookie ha_user=bob --header "Authorization: ${bob}")
shared=$(request --fail "${as_bob[@]}" "${ingress}/api/v1/users/self" \
    | jq --exit-status --raw-output '.item.defaultGroupId') || fail "could not look up the inventory"
request "${json[@]}" "${as_bob[@]}" --output /dev/null --data '{"name":"Bob only"}' \
    "${ingress}/api/v1/groups" || fail "could not create a second inventory"
expect "deleting the shared inventory" 400 \
    "$(status --request DELETE "${as_bob[@]}" --header "X-Tenant: ${shared}" "${ingress}/api/v1/groups")"

if command -v chromedriver >/dev/null; then
    node "${here}/sidebar.mjs" "${ingress}" || fail "signing in does not work in a browser"
else
    echo "smoke: no chromedriver here, so the pages were not tried in a browser"
fi

# --- What is stored outlives the container ------------------------------------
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
    status --header 'Content-Type: application/json' --header "X-Forwarded-For: $1" \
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

# The setting is turned off at the same time, which takes a restart as well.
stop_addon
docker rm "${id}-addon" >/dev/null
set_options false
start_addon

expect "signing in with the setting off" 401 "$(try_sign_in "${ingress}" --cookie ha_user=alice)"
expect "an earlier session with the setting off" 401 "$(session "${alice}" alice)"
expect "the same on an account with a password" 401 "$(session "${bob}" bob)"
request "${json[@]}" --output /dev/null --data \
    "{\"username\":\"bob@home-assistant.invalid\",\"password\":\"${password}\"}" \
    "${direct}/api/v1/users/login" || fail "a password does not keep an account usable with the setting off"

auth=$(token) || fail "the account is gone after replacing the container"
request "${json[@]}" --header "Authorization: ${auth}" "${ingress}/api/v1/tags" \
    | jq --exit-status 'any(.[]; .name == "kept across an update")' >/dev/null \
    || fail "the tag is gone after replacing the container"
[[ "$(docker exec "${id}-addon" sha256sum /data/homebox/api_key_pepper)" == "${pepper}" ]] \
    || fail "the API key pepper changed, which invalidates every API key"

# --- A Supervisor that lets people claim to be an administrator --------------
docker rm --force "${id}-addon" >/dev/null
set_options true
set_supervisor 2026.10.3
start_addon
expect "signing in on a Supervisor before 2026.10.4" 401 \
    "$(try_sign_in "${ingress}" --cookie ha_user=alice)"

echo "smoke: ${image} runs Homebox ${running}, works through Ingress, signs in Home Assistant users and keeps its data"
