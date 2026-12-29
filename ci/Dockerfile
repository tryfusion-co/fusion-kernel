# The toolchain of a release build: Debian 13, base image by digest, packages from one
# snapshot.debian.org instant, so a build next year uses the same compiler.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
ARG SNAPSHOT=20261201T000000Z
RUN rm -f /etc/apt/sources.list.d/* \
 && printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/%s %s main\n' \
      "debian/$SNAPSHOT" trixie "debian/$SNAPSHOT" trixie-updates \
      "debian-security/$SNAPSHOT" trixie-security > /etc/apt/sources.list \
 && apt-get -o Acquire::Retries=5 update \
 && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
      build-essential flex bison bc libssl-dev libelf-dev libdw-dev dpkg-dev debhelper pahole \
      rsync cpio kmod python3 gpg gpg-agent gpgv curl ca-certificates xz-utils zstd openssl git ccache \
 && rm -rf /var/lib/apt/lists/*
