ARG BUILD_FROM="ghcr.io/hassio-addons/base:22.0.1"

# The Homebox release this add-on ships. The checksum is that of GitHub's
# source archive for the tag; move both together:
#
#   curl -fsSL https://github.com/sysadminsmedia/homebox/archive/v<version>.tar.gz | sha256sum
ARG HOMEBOX_VERSION="0.27.1"
ARG HOMEBOX_SHA256="db2e13136dd046d644ee173924a4bfd596f6954598eb064acc4b3153b3993c17"

# Homebox's frontend is a Nuxt application that the backend serves out of its
# own executable, so it has to be built before the backend is compiled.
#
# What comes out is JavaScript and CSS, which is the same whatever it was built
# on, so this stage is pinned to the machine doing the building. Left to follow
# the target, an aarch64 image built on an amd64 machine would run the whole
# Node toolchain under emulation for no benefit.
# hadolint ignore=DL3029
FROM --platform=${BUILDPLATFORM} node:24.24.0@sha256:94e2ee3f505eff24c7ce2b866a6df9285f9652c42c9beefd1070ec3effc13e1f AS frontend
ARG HOMEBOX_VERSION
ARG HOMEBOX_SHA256

ENV \
    NUXT_TELEMETRY_DISABLED=1

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

WORKDIR /usr/src/homebox

# Homebox addresses everything from the site root, which is the one thing that
# stops it working under Home Assistant Ingress. The patches point it at
# SUB_PATH instead, a value NGINX writes into the page per request. The first
# adds the plugin that reads it back and moves the whole API onto it; the
# second fixes the addresses the browser resolves itself, where no plugin can
# reach.
#
# The third is this add-on's own: it signs in whoever Home Assistant has signed
# in already. It changes the backend as well as the frontend.
COPY patches /patches

# pnpm is installed at the version Homebox's own package.json names, so it
# moves with Homebox instead of being a pin of its own.
# hadolint ignore=DL3003,DL3016
RUN \
    curl -fsSL -o /tmp/homebox.tar.gz \
        "https://github.com/sysadminsmedia/homebox/archive/v${HOMEBOX_VERSION}.tar.gz" \
    && echo "${HOMEBOX_SHA256}  /tmp/homebox.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/homebox.tar.gz --strip-components=1 -C /usr/src/homebox \
    \
    && patch -p1 < /patches/ingress-base-path.patch \
    && patch -p1 < /patches/ingress-absolute-urls.patch \
    && patch -p1 < /patches/home-assistant-sign-in.patch \
    \
    && cd /usr/src/homebox/frontend \
    && npm install --global "$(node --print 'require("./package.json").packageManager')" \
    && CI=true pnpm install --frozen-lockfile \
    && pnpm build

# The backend is a single Go binary with the frontend built into it. Go
# cross-compiles, so this stage is pinned to the build machine as well and the
# architecture to produce is passed in rather than emulated.
# hadolint ignore=DL3029
FROM --platform=${BUILDPLATFORM} golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS backend
ARG BUILD_ARCH=amd64
ARG HOMEBOX_VERSION

WORKDIR /usr/src/homebox

COPY --from=frontend /usr/src/homebox/backend /usr/src/homebox/backend
COPY --from=frontend /usr/src/homebox/frontend/.output/public/ /usr/src/homebox/backend/app/api/static/public/

# Homebox reaches for the image codecs by name at runtime rather than linking
# them in, which is what leaves the binary asking for a dynamic loader despite
# being pure Go. Building natively, Go writes down the loader of the machine it
# ran on; cross-compiling, it falls back to the one glibc uses, which does not
# exist on Alpine. Naming it here is what keeps the aarch64 build runnable.
# hadolint ignore=DL3003
RUN \
    case "${BUILD_ARCH}" in \
        amd64) ARCH="amd64"; INTERPRETER="/lib/ld-musl-x86_64.so.1" ;; \
        aarch64) ARCH="arm64"; INTERPRETER="/lib/ld-musl-aarch64.so.1" ;; \
        *) echo "Unsupported BUILD_ARCH: ${BUILD_ARCH}" >&2; exit 1 ;; \
    esac \
    \
    && cd /usr/src/homebox/backend \
    && CGO_ENABLED=0 GOOS=linux GOARCH="${ARCH}" go build \
        -trimpath \
        -ldflags "-s -w -I ${INTERPRETER} -X main.version=v${HOMEBOX_VERSION}" \
        -o /homebox \
        ./app/api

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

# The image libraries are what Homebox loads to make thumbnails of photos that
# are not already JPEG or PNG, which is most of what a phone camera produces.
# NGINX faces Ingress and the network; Homebox itself only listens on loopback.
#
# Pinned to the minor version and not to the exact package: Alpine deletes a
# package's old build when it publishes a fixed one, so an exact pin fails the
# build until somebody moves it. The Alpine release itself is pinned by the
# base image.
RUN \
    apk add --no-cache \
        libavif~=1.4 \
        libheif~=1.23 \
        libjxl~=0.12 \
        libwebp~=1.6 \
        nginx~=1.30 \
    && rm -rf /etc/nginx

COPY --from=backend /homebox /usr/bin/homebox

COPY rootfs /

HEALTHCHECK \
    CMD ["curl", "--silent", "--fail", "http://127.0.0.1:47745/api/v1/status"]

LABEL \
    io.hass.name="${BUILD_NAME}" \
    io.hass.description="${BUILD_DESCRIPTION}" \
    io.hass.arch="${BUILD_ARCH}" \
    io.hass.type="addon" \
    io.hass.version="${BUILD_VERSION}" \
    org.opencontainers.image.created="${BUILD_DATE}" \
    org.opencontainers.image.revision="${BUILD_REF}" \
    org.opencontainers.image.source="https://github.com/${BUILD_REPOSITORY}" \
    org.opencontainers.image.version="${BUILD_VERSION}"
