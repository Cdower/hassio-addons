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

cleanup() {
    docker rm --force "${name}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

fail() {
    echo "confined-start: $*" >&2
    echo "--- container log ---" >&2
    docker logs "${name}" >&2 2>&1 || true
    exit 1
}

docker run --detach --name "${name}" \
    --cap-drop ALL --read-only \
    --tmpfs /run:exec --tmpfs /tmp:noexec --tmpfs /data:noexec \
    "${image}" >/dev/null

# With no Supervisor to hand out a broker, a healthy start gets as far as the
# bridge saying so and settling down to try again. By then s6-overlay has
# brought the service up, bashio has run, and Python has imported everything
# the add-on uses.
deadline=$((SECONDS + 60))
until docker logs "${name}" 2>&1 | grep --quiet 'Retrying in 30 seconds'; do
    if [[ "$(docker inspect --format '{{.State.Running}}' "${name}")" != "true" ]]; then
        fail "the container stopped before the bridge was up"
    fi
    if ((SECONDS >= deadline)); then
        fail "the bridge was not up after 60 seconds"
    fi
    sleep 1
done

if docker logs "${name}" 2>&1 \
    | grep --ignore-case --extended-regexp \
        'read-only file system|permission denied|operation not permitted|traceback'; then
    fail "the start-up log shows something the restrictions got in the way of"
fi

docker stop --time 10 "${name}" >/dev/null
code=$(docker inspect --format '{{.State.ExitCode}}' "${name}")
if [[ "${code}" != "0" ]]; then
    fail "the container exited with ${code} when stopped"
fi

echo "confined-start: ${image} starts and stops cleanly under the profile's restrictions"
