FROM debian:12.11-slim@sha256:b1a741487078b369e78119849663d7f1a5341ef2768798f7b7406c4240f86aef

ARG BUNDLE_PROFILE=gui
ENV BUNDLE_PROFILE=$BUNDLE_PROFILE
ENV DEBIAN_FRONTEND=noninteractive
COPY snapshot.sources /tmp/mate-snapshot.sources
COPY snapshot.sha256 /tmp/mate-snapshot.sha256
RUN case "$BUNDLE_PROFILE" in gui) extra="python3 qt6-base-dev qt6-base-dev-tools";; steamos-x86_64-headless-v1) extra=python3; cp /tmp/mate-snapshot.sources /etc/apt/sources.list.d/debian.sources;; *) exit 1;; esac \
 && apt-get update \
 && if [ "$BUNDLE_PROFILE" = steamos-x86_64-headless-v1 ]; then (cd /var/lib/apt/lists && sha256sum -c /tmp/mate-snapshot.sha256); fi \
 && apt-get install -y --no-install-recommends \
      binutils build-essential ca-certificates cmake git libdrm-dev \
      libsystemd-dev libudev-dev libx11-dev libxrandr-dev patchelf \
      dbus-daemon pkg-config $extra rsync zstd \
 && rm -rf /var/lib/apt/lists/*
