# syntax=docker/dockerfile:1

FROM debian:bookworm-slim AS builder

ARG TARGETARCH=amd64
ARG SHAIRPORT_SYNC_REF=master
ARG NQPTP_REF=main
ARG RAOP_AM_MODEL=""
ARG ENABLE_MRP_RELAY=0
ARG APPLE_HOME_PSI_UPPERCASE=0
ARG APPLE_HOME_CONTROL_EXPERIMENT=0

RUN set -eux; \
    if [ "$TARGETARCH" != "amd64" ]; then \
      echo "This project targets linux/amd64 for UGREEN DXP4800 Pro. Set platform: linux/amd64." >&2; \
      exit 1; \
    fi

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      build-essential \
      git \
      autoconf \
      automake \
      libtool \
      pkg-config \
      ca-certificates \
      xxd \
      libpopt-dev \
      libconfig-dev \
      libasound2-dev \
      avahi-daemon \
      libavahi-client-dev \
      libssl-dev \
      libsoxr-dev \
      libsndfile1-dev \
      libplist-dev \
      libplist-utils \
      libsodium-dev \
      uuid-dev \
      libgcrypt20-dev \
      libavutil-dev \
      libavcodec-dev \
      libavformat-dev \
      libswresample-dev \
      libglib2.0-dev \
      python3-minimal \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src

RUN set -eux; \
    git clone https://github.com/mikebrady/nqptp.git; \
    cd nqptp; \
    git checkout "$NQPTP_REF"; \
    autoreconf -fi; \
    ./configure --prefix=/usr; \
    make -j"$(nproc)"; \
    make DESTDIR=/opt/root install

COPY build/test-ap2-seek.py build/patches/ap2-seek-resume.patch /src/
COPY build/test-ap2-stream.py build/patches/ap2-buffered-timeline.patch /src/
COPY build/patches/ap2-seek-anchor.patch /src/
COPY build/live-eq.h build/test-live-eq.c build/patches/live-eq.patch /src/
COPY build/patch-model.py build/nas-device-id.h /src/
COPY build/patches/601ec0d-apple-home-psi.patch /src/
COPY build/patches/2181-homekit-control.patch build/test-homekit-identity.c /src/
COPY build/patches/alsa-recover-xrun-before-write.patch build/test-alsa-xrun.py /src/

RUN set -eux; \
    git clone https://github.com/mikebrady/shairport-sync.git; \
    cd shairport-sync; \
    git checkout "$SHAIRPORT_SYNC_REF"; \
    git apply /src/ap2-seek-resume.patch; \
    cp /src/live-eq.h .; \
    git apply /src/live-eq.patch; \
    git apply /src/ap2-buffered-timeline.patch; \
    git apply /src/ap2-seek-anchor.patch; \
    python3 /src/test-ap2-seek.py .; \
    python3 /src/test-ap2-stream.py .; \
    cc -O2 -Wall -Wextra -Werror -pthread /src/test-live-eq.c -lm -o /tmp/test-live-eq; \
    /tmp/test-live-eq; \
    git apply /src/alsa-recover-xrun-before-write.patch; \
    python3 /src/test-alsa-xrun.py audio_alsa.c; \
    if [ "$APPLE_HOME_PSI_UPPERCASE" = 1 ]; then \
      git apply /src/601ec0d-apple-home-psi.patch; \
    fi; \
    if [ "$APPLE_HOME_CONTROL_EXPERIMENT" = 1 ]; then \
      git apply /src/2181-homekit-control.patch; \
    fi; \
    cp /src/nas-device-id.h .; \
    python3 /src/patch-model.py . "$RAOP_AM_MODEL"; \
    set --; \
    if [ "$ENABLE_MRP_RELAY" = 1 ]; then set -- --with-mrp-relay; fi; \
    autoreconf -fi; \
    ./configure --prefix=/usr --sysconfdir=/etc \
      --with-alsa \
      --with-soxr \
      --with-convolution \
      --with-avahi \
      --with-ssl=openssl \
      --with-airplay-2 \
      --with-metadata \
      --with-metadata-pipe \
      --with-dbus-interface \
      --with-mpris-interface "$@"; \
    make -j"$(nproc)"; \
    if [ "$APPLE_HOME_CONTROL_EXPERIMENT" = 1 ]; then \
      cc -DCONFIG_GCRYPT -pthread -I. /src/test-homekit-identity.c \
        lib_pair_ap.a $(pkg-config --cflags --libs libgcrypt libsodium libplist-2.0) \
        -o /tmp/test-homekit-identity; \
      /tmp/test-homekit-identity; \
    fi; \
    make DESTDIR=/opt/root install

FROM debian:bookworm-slim AS runtime

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      alsa-utils \
      avahi-daemon \
      avahi-utils \
      dbus \
      ca-certificates \
      tzdata \
      procps \
      libpopt0 \
      libconfig9 \
      libasound2 \
      libavahi-client3 \
      libssl3 \
      libsoxr0 \
      libsndfile1 \
      libplist3 \
      libsodium23 \
      uuid-runtime \
      libgcrypt20 \
      libavutil57 \
      libavcodec59 \
      libavformat59 \
      libswresample4 \
      libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

LABEL io.htx996.live-eq="1"
ENV TZ=Asia/Shanghai

COPY --from=builder /opt/root/ /
COPY build/entrypoint.sh /usr/local/bin/entrypoint.sh

RUN chmod +x /usr/local/bin/entrypoint.sh && mkdir -p /config /run/dbus \
    && adduser --system --group --no-create-home shairport-sync \
    && dbus-uuidgen --ensure

VOLUME ["/config"]
HEALTHCHECK --interval=15s --timeout=3s --start-period=15s --retries=3 \
  CMD test -s /run/shairport-sync/receiver.pid && \
      kill -0 "$(cat /run/shairport-sync/receiver.pid)" && \
      dbus-send --bus=unix:path=/run/shairport-sync/media-bus --print-reply --reply-timeout=1000 \
      --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.GetId >/dev/null
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
