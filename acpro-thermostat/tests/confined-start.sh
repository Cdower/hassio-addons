#!/usr/bin/env bash
# Starts the add-on image under the restrictions its AppArmor profile
# (../apparmor.txt) puts on it, and checks that it comes up and stops cleanly.
#
# CI cannot load an AppArmor profile, but each thing the profile takes away
# has a Docker option that takes away the same thing: no capabilities, an
# image that cannot be written to, and /tmp and /data that cannot be run
# from. A base image update that starts needing one of them -- a new
# s6-overlay that writes outside /run, say -- fails here instead of on the
# first Home Assistant that installs it.
#
#   tests/confined-start.sh <image>
set -euo pipefail

image=${1:?usage: confined-start.sh <image>}
name="acpro-confined-start-$$"
scratch=$(mktemp -d)

cleanup() {
    docker rm --force "${name}" >/dev/null 2>&1 || true
    rm -rf "${scratch}"
}
trap cleanup EXIT

log() {
    docker logs "${name}" 2>&1 || true
}

fail() {
    echo "confined-start: $*" >&2
    echo "--- container log ---" >&2
    log >&2
    exit 1
}

# Options that take the add-on past its configuration and into the code that
# talks to the network, with nothing on the other end: a broker it is never
# asked to connect to, and a control address nothing answers at.
cat > "${scratch}/options.json" <<'JSON'
{"mqtt_host": "127.0.0.1", "device_host": "127.0.0.1", "request_timeout": 0.5}
JSON
# Docker keeps these three writable even in a read-only container, and the
# profile does not, so they are put out of reach the same way.
echo "127.0.0.1 localhost" > "${scratch}/hosts"
echo "confined" > "${scratch}/hostname"
: > "${scratch}/resolv.conf"
chmod a+r "${scratch}"/*

docker run --detach --name "${name}" \
    --cap-drop ALL --read-only \
    --tmpfs /run:exec --tmpfs /tmp:noexec --tmpfs /data:noexec \
    --volume "${scratch}/options.json:/data/options.json:ro" \
    --volume "${scratch}/hosts:/etc/hosts:ro" \
    --volume "${scratch}/hostname:/etc/hostname:ro" \
    --volume "${scratch}/resolv.conf:/etc/resolv.conf:ro" \
    "${image}" >/dev/null

# A healthy start gets as far as asking the control address, hearing nothing
# and settling down to try again. By then s6-overlay has brought the service
# up, bashio has run, and Python has imported everything the add-on uses,
# read its options, opened its socket and sent from it.
deadline=$((SECONDS + 60))
until grep --quiet 'Retrying in 30 seconds' <<<"$(log)"; do
    if [[ "$(docker inspect --format '{{.State.Running}}' "${name}")" != "true" ]]; then
        fail "the container stopped before the bridge was up"
    fi
    if ((SECONDS >= deadline)); then
        fail "the bridge was not up after 60 seconds"
    fi
    sleep 1
done

if ! grep --quiet 'No AC Pro control answered' <<<"$(log)"; then
    fail "the bridge did not get as far as looking for the control"
fi

if grep --ignore-case --extended-regexp \
    'read-only file system|permission denied|operation not permitted|traceback' <<<"$(log)"; then
    fail "the start-up log shows something the restrictions got in the way of"
fi

docker stop --time 10 "${name}" >/dev/null
code=$(docker inspect --format '{{.State.ExitCode}}' "${name}")
if [[ "${code}" != "0" ]]; then
    fail "the container exited with ${code} when stopped"
fi

echo "confined-start: ${image} starts and stops cleanly under the profile's restrictions"
