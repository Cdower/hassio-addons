ARG BUILD_FROM="ghcr.io/new-usemame/calibre-web-nextgen:v4.1.121"

# uv (https://docs.astral.sh/uv/) installs the add-on's Python dependencies
# from pyproject.toml / uv.lock. This stage only supplies the binary, which is
# bind-mounted into the one RUN step that needs it: nothing from it is in the
# released image. Pinned by tag and digest; Dependabot moves both. Keep the
# version in step with the uv set up in .github/workflows/ci.yaml.
FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

# hadolint ignore=DL3006
FROM ${BUILD_FROM}

ARG BUILD_ARCH
ARG BUILD_DATE
ARG BUILD_DESCRIPTION
ARG BUILD_NAME
ARG BUILD_REF
ARG BUILD_REPOSITORY
ARG BUILD_VERSION

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# LSIO base remaps its `abc` user to PUID:PGID at s6-overlay startup. HA's
# Supervisor owns /share and /media as 1000:1000, so without this the app
# (default 911:911) cannot write library_path / ingest_path.
ENV PUID=1000 \
    PGID=1000

# How long s6 waits at shutdown for the services to stop (default 5000 ms)
# before signalling whatever is left and, S6_KILL_GRACETIME (3000 ms) later,
# killing it. CWA stops first and the metadata_db_export exporter last, with a
# final copy of metadata.db to the NAS that a slow share or a large library
# can stretch past 5 s. Leaves room under config.yaml's `timeout: 30`, the
# Supervisor's own limit for the whole stop. Services that stop sooner are
# not held up by it.
ENV S6_SERVICES_GRACETIME=25000

# Opt in to user-installed Calibre plugins, which is what makes the add-on's
# `plugins_path` option actually work.
#
# CWA v4.0.6 exported `CALIBRE_CONFIG_DIR=/config/.config/calibre`. Calibre
# reads `CALIBRE_CONFIG_DIRECTORY`; it has never recognised that name, so the
# variable was inert and plugin loading only ever worked by accident of HOME.
# That is why the add-on used to warn about hand-writing `customize.py.json`.
# The NextGen base drops the misspelled name and gates the correctly-spelled
# one behind `CWA_CALIBRE_USER_PLUGINS`, which
# `cps/services/calibre_user_plugins.py` applies per Calibre subprocess
# (ingest, convert, cover-enforcer, embed-metadata). Setting the opt-in here
# turns that on image-wide and lets the boot-time `auto_library` pass register
# every .zip under `plugins_path` with `calibre-customize -a`.
#
# `CALIBRE_CONFIG_DIRECTORY` is then also set globally, for the Calibre
# invocations that do not route through that helper (`calibre-customize`
# itself, anything an operator runs from the add-on shell) so they all resolve
# the same directory the add-on bind-mounts `plugins_path` over. The base
# image deliberately omits it because a global value would force plugin
# loading on for every subprocess — here that is the intent, not a side
# effect. Nothing loads unless the operator puts a plugin in `plugins_path`.
ENV CWA_CALIBRE_USER_PLUGINS=1 \
    CALIBRE_CONFIG_DIRECTORY=/config/.config/calibre

# Install bashio so init scripts can use bashio::config / bashio::log.
# Base image is Ubuntu Noble (LSIO base) — jq is already present but pin it.
ARG BASHIO_VERSION="0.16.2"
# hadolint ignore=DL3008
RUN \
    apt-get update \
    && apt-get install -y --no-install-recommends \
        jq \
        curl \
        ca-certificates \
    && curl -fsSL "https://github.com/hassio-addons/bashio/archive/v${BASHIO_VERSION}.tar.gz" \
        | tar -xzf - -C /tmp \
    && mv "/tmp/bashio-${BASHIO_VERSION}/lib" /usr/lib/bashio \
    && ln -s /usr/lib/bashio/bashio /usr/bin/bashio \
    && rm -rf "/tmp/bashio-${BASHIO_VERSION}" /var/lib/apt/lists/*

# nginx + PyJWT power the optional Cloudflare Access mode: nginx fronts CWA
# (LAN header-stripping listener on 8083, JWT-gated listener on 8085) and the
# verifier validates Cf-Access-Jwt-Assertion with PyJWT. Ubuntu's nginx-core
# includes http_auth_request_module.
#
# PyJWT is the add-on's own Python dependency: pyproject.toml declares it and
# uv.lock pins it, so `uv export` of the lock is a hash-pinned requirements
# file that uv installs into the base image's /lsiopy venv, whose
# `cryptography` (upstream pyproject.toml) provides the RS256 backend.
# `--locked` fails the build if uv.lock no longer matches pyproject.toml, so
# an edit made without `uv lock` cannot ship the old pin. `--no-default-groups`
# leaves out the `test` dependency group (pytest and the cryptography/werkzeug
# pins CI needs), which never reaches the image.
COPY pyproject.toml uv.lock /tmp/cwa-addon/
# hadolint ignore=DL3008
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    apt-get update \
    && apt-get install -y --no-install-recommends nginx \
    && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default \
    && uv export --project /tmp/cwa-addon --locked --no-default-groups \
        --no-emit-project --output-file /tmp/cwa-addon/requirements.txt \
    && uv pip install --python /lsiopy/bin/python3 --no-cache \
        --require-hashes --requirements /tmp/cwa-addon/requirements.txt \
    && rm -rf /tmp/cwa-addon

# cifs-utils provides mount.cifs for the optional `smb_share` option: the
# add-on mounts the share itself so it can choose the files' owner (Home
# Assistant's Network Storage mounts CIFS as root-only-writable). The mount is
# permitted by the add-on's AppArmor profile (apparmor.txt).
# hadolint ignore=DL3008
RUN \
    apt-get update \
    && apt-get install -y --no-install-recommends cifs-utils \
    && rm -rf /var/lib/apt/lists/*

# Install Tailscale. Userspace networking mode (set via the s6 run script)
# means no /dev/net/tun, NET_ADMIN, or NET_RAW required — tailscaled runs as
# a userspace SOCKS/HTTP proxy and `tailscale serve` exposes localhost:8083
# to the tailnet. Tarball is fetched over HTTPS from the official publisher
# and verified against per-arch sha256 pinned below; bump TAILSCALE_VERSION
# and both hashes together when upgrading.
ARG TAILSCALE_VERSION="1.106.4"
ARG TAILSCALE_SHA256_AMD64="b2ed0c7b6109669d690ceef57e9112a0fc24f45c5cafacdc2ae999a91d1050f1"
ARG TAILSCALE_SHA256_ARM64="60f9338104b1fef6cb1a9bfc2343ada46af245f31ec725851df267b8fa4d987d"
RUN \
    case "${BUILD_ARCH}" in \
        amd64) TS_ARCH=amd64; TS_SHA256="${TAILSCALE_SHA256_AMD64}" ;; \
        aarch64) TS_ARCH=arm64; TS_SHA256="${TAILSCALE_SHA256_ARM64}" ;; \
        *) echo "Unsupported BUILD_ARCH: ${BUILD_ARCH}" >&2; exit 1 ;; \
    esac \
    && mkdir -p /opt/tailscale \
    && curl -fsSL -o /tmp/tailscale.tgz \
        "https://pkgs.tailscale.com/stable/tailscale_${TAILSCALE_VERSION}_${TS_ARCH}.tgz" \
    && echo "${TS_SHA256}  /tmp/tailscale.tgz" | sha256sum -c - \
    && tar -xzf /tmp/tailscale.tgz -C /opt/tailscale --strip-components=1 \
    && rm -f /tmp/tailscale.tgz \
    && rm -rf /opt/tailscale/systemd \
    && ln -sf /opt/tailscale/tailscale /usr/local/bin/tailscale \
    && ln -sf /opt/tailscale/tailscaled /usr/local/bin/tailscaled

COPY rootfs /

LABEL \
    io.hass.name="${BUILD_NAME}" \
    io.hass.description="${BUILD_DESCRIPTION}" \
    io.hass.arch="${BUILD_ARCH}" \
    io.hass.type="addon" \
    io.hass.version="${BUILD_VERSION}" \
    org.opencontainers.image.created="${BUILD_DATE}" \
    org.opencontainers.image.revision="${BUILD_REF}" \
    org.opencontainers.image.source="${BUILD_REPOSITORY}" \
    org.opencontainers.image.version="${BUILD_VERSION}"
