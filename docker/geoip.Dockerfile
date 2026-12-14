# Puts the country and ASN databases listed in deps/downloads.lock into the geoip-data volume
# (/opt/geoip) and exits. deps/fetch.sh downloads a file only when the volume does not already
# hold it with the SHA-256 in the lock. FETCH_ONLY=files: the public files only; the private
# assets of the lock are not this image's (it has no checkout of them and no placeholders/).
FROM alpine:3.18

# fetch.sh is POSIX sh; busybox has sha256sum, cmp, mktemp and sed, curl is added.
RUN apk add --no-cache curl

COPY deps/downloads.lock /fetch/deps/downloads.lock
COPY deps/fetch.sh /fetch/deps/fetch.sh

ENV FETCH_ROOT=/opt
ENV FETCH_LOCK=/fetch/deps/downloads.lock
ENV FETCH_ONLY=files

CMD ["sh", "/fetch/deps/fetch.sh"]
