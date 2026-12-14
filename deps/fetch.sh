#!/bin/sh
# Puts in place everything this repository needs from outside it, as listed in downloads.lock.
#
#   scripts/fetch.sh                  (or `make fetch`)
#   scripts/fetch.sh --require-real   fail without the private assets (release builds)
#
# downloads.lock is the one list of what a build downloads. It is written in blocks:
#
#   [geoip.dat]                 a public file, named for the reader
#   what    = ...               what it is, where it comes from, its licence: for the reader,
#   source  = ...               not read by this script
#   licence = ...
#   url     = https://...       where it is downloaded from
#   sha256  = ...               the checksum the file must have
#   to      = path/in/the/repository        one line per place that gets a copy
#
#   [xray-windows]              a public .zip archive, unpacked whole
#   url     = https://...zip
#   sha256  = ...               the checksum of the archive
#   unpack  = path/of/a/folder  where its files go (instead of `to`)
#   target  = windows           taken only when FETCH_TARGET=windows (see below)
#
#   [private assets]            the operator's private assets repository
#   platform = ios              which platform's files to take
#   tag      = v1               at which tag
#
#   [private payment providers] the operator's package of payment providers (backend)
#   tag      = v1               at which tag
#
# A public file is downloaded only when no `to` path already holds a file with that SHA-256,
# and a download with another checksum is refused. Paths are relative to the repository root
# (or to FETCH_ROOT when it is set).
#
# The private assets are licensed artwork and content that is not part of the public code.
# Without access to them the stand-ins from placeholders/ are copied instead, so a public clone
# still builds. They are looked for in DUALITY_ASSETS_DIR, then ../assets or ../duality-assets,
# then cloned from ASSETS_REPO_URL (CI) into .assets-cache/. A repository without placeholders/
# gets nothing in their place.
#
# The private payment providers are cloned from PROVIDERS_REPO_URL into providers/package, which
# the backend's image installs (its docs/PAYMENT_METHODS.md). Without it nothing is there and every
# payment method of the catalogue is shown as unavailable.
#
# FETCH_ONLY=files takes only the public files, FETCH_ONLY=assets only the private assets,
# FETCH_ONLY=providers only the payment providers (for a step that must not do the others: an
# image that holds no private files, a build phase that must not download).
#
# A block with a `target` is taken only when FETCH_TARGET names that target: in the flutter
# repository the Android build (Gradle runs this script with no FETCH_TARGET) does not download
# the Windows tunnel; `FETCH_TARGET=windows sh deps/fetch.sh` (`make fetch-windows`) takes it.
#
# PYTHON names the Python interpreter for the assets repository's sync.py (default: python3;
# the Windows runner has `python`). Paths must not contain spaces. With every file in place the
# script uses no network.
#
# The script, downloads.lock and placeholders/ live together in deps/ at the root of the repository;
# a repository that still has them at the root (scripts/fetch.sh, downloads.lock, placeholders/) is
# read the same way.
#
# This file is the same in every repository that has it. The one to edit is fetch/fetch.sh in
# https://github.com/dualityvpn/config; the copies are checked against it in CI.

set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -f "$ROOT/deps/downloads.lock" ]; then DEPS="$ROOT/deps"; else DEPS="$ROOT"; fi
LOCK="${FETCH_LOCK:-$DEPS/downloads.lock}"
PLACEHOLDERS="$DEPS/placeholders"
TARGET="${FETCH_ROOT:-$ROOT}"
ONLY="${FETCH_ONLY:-}"
FETCH_TARGET="${FETCH_TARGET:-}"
REQUIRE_REAL=0
[ "${1:-}" = "--require-real" ] && REQUIRE_REAL=1

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d ' ' -f 1
    else
        shasum -a 256 "$1" | cut -d ' ' -f 1
    fi
}

matches() {
    [ -f "$1" ] && [ "$(sha256_of "$1")" = "$2" ]
}

fetch_file() {
    sha256="$1"
    url="$2"
    shift 2

    source=""
    for destination in "$@"; do
        if matches "$TARGET/$destination" "$sha256"; then
            source="$TARGET/$destination"
            break
        fi
    done

    downloaded=""
    if [ -z "$source" ]; then
        downloaded="$(mktemp "${TMPDIR:-/tmp}/fetch.XXXXXX")"
        source="$downloaded"
        echo "fetch: downloading $url"
        if ! curl -fsSL --retry 3 -o "$source" "$url"; then
            rm -f "$downloaded"
            echo "error: could not download $url" >&2
            exit 1
        fi
        if ! matches "$source" "$sha256"; then
            rm -f "$downloaded"
            echo "error: $url does not have the SHA-256 written in downloads.lock" >&2
            exit 1
        fi
    fi

    for destination in "$@"; do
        mkdir -p "$(dirname "$TARGET/$destination")"
        cmp -s "$source" "$TARGET/$destination" || cp "$source" "$TARGET/$destination"
    done
    [ -z "$downloaded" ] || rm -f "$downloaded"
}

# Unpacks the archive at $2 (checked by its SHA-256, $1) into the folder $3. A file .sha256 in
# the folder records which archive it holds, so an unchanged archive is not downloaded again.
fetch_archive() {
    sha256="$1"
    url="$2"
    folder="$TARGET/$3"

    if [ -f "$folder/.sha256" ] && [ "$(cat "$folder/.sha256")" = "$sha256" ]; then
        return 0
    fi

    archive="$(mktemp "${TMPDIR:-/tmp}/fetch.XXXXXX")"
    echo "fetch: downloading $url"
    if ! curl -fsSL --retry 3 -o "$archive" "$url"; then
        rm -f "$archive"
        echo "error: could not download $url" >&2
        exit 1
    fi
    if ! matches "$archive" "$sha256"; then
        rm -f "$archive"
        echo "error: $url does not have the SHA-256 written in downloads.lock" >&2
        exit 1
    fi

    rm -rf "$folder"
    mkdir -p "$folder"
    if command -v unzip >/dev/null 2>&1; then
        unzip -q -o "$archive" -d "$folder"
    elif command -v powershell.exe >/dev/null 2>&1; then
        mv "$archive" "$archive.zip"
        archive="$archive.zip"
        powershell.exe -NoProfile -Command "Expand-Archive -Force -LiteralPath '$(cygpath -w "$archive")' -DestinationPath '$(cygpath -w "$folder")'"
    else
        rm -f "$archive"
        echo "error: unzip is needed to unpack $url" >&2
        exit 1
    fi
    rm -f "$archive"
    printf '%s' "$sha256" > "$folder/.sha256"
}

assets_checkout() {
    for dir in "${DUALITY_ASSETS_DIR:-}" "$ROOT/../assets" "$ROOT/../duality-assets" "$ROOT/.assets-cache"; do
        if [ -n "$dir" ] && [ -f "$dir/sync.py" ]; then
            (cd "$dir" && pwd)
            return 0
        fi
    done
    return 1
}

fetch_assets() {
    platform="$1"
    tag="$2"

    # The clone made for CI holds one tag. On a machine that keeps it between builds (a server
    # that builds its own image) a newer tag in downloads.lock is not in it: take a new clone.
    if [ -n "${ASSETS_REPO_URL:-}" ] && [ -d "$ROOT/.assets-cache/.git" ] \
        && ! git -C "$ROOT/.assets-cache" rev-parse --quiet --verify "refs/tags/$tag" >/dev/null; then
        rm -rf "$ROOT/.assets-cache"
    fi

    if ! assets_checkout >/dev/null && [ -n "${ASSETS_REPO_URL:-}" ]; then
        # No line-ending conversion: the manifest's checksums are of the files as committed, and
        # Git for Windows would otherwise hand out text files with CRLF.
        git clone --quiet --depth 1 --branch "$tag" -c core.autocrlf=false -c core.eol=lf \
            "$ASSETS_REPO_URL" "$ROOT/.assets-cache"
    fi

    if checkout="$(assets_checkout)"; then
        "${PYTHON:-python3}" "$checkout/sync.py" --platform "$platform" --dest "$ROOT" --ref "$tag"
        return 0
    fi

    if [ "$REQUIRE_REAL" = "1" ]; then
        echo "error: this build needs the private assets and no checkout of the assets repository was found." >&2
        echo "error: set DUALITY_ASSETS_DIR, or ASSETS_REPO_URL in CI (see the header of fetch.sh)." >&2
        exit 1
    fi

    if [ ! -d "$PLACEHOLDERS" ]; then
        echo "warning: assets repository not found; this repository has no stand-ins, nothing is put in place."
        return 0
    fi

    echo "warning: assets repository not found; using the stand-ins from placeholders/."
    (cd "$PLACEHOLDERS" && find . -type f) | while IFS= read -r file; do
        mkdir -p "$ROOT/$(dirname "$file")"
        # Only what differs is copied, so an unchanged file keeps its timestamp and nothing is rebuilt.
        cmp -s "$PLACEHOLDERS/$file" "$ROOT/$file" || cp "$PLACEHOLDERS/$file" "$ROOT/$file"
    done
}

fetch_providers() {
    tag="$1"
    # What a former run put there is replaced: the image gets the tag downloads.lock names, or nothing.
    rm -rf "$ROOT/providers/package"
    if [ -z "${PROVIDERS_REPO_URL:-}" ]; then
        echo "warning: PROVIDERS_REPO_URL is not set; no payment providers, every payment method is shown as unavailable."
        return 0
    fi
    git clone --quiet --depth 1 --branch "$tag" "$PROVIDERS_REPO_URL" "$ROOT/providers/package"
    # The clone's remote URL can hold a token: only the files stay.
    rm -rf "$ROOT/providers/package/.git"
}

# One block of downloads.lock, collected while reading and acted on when the next one starts.
section=""
url=""
sha256=""
destinations=""
unpack=""
block_target=""
platform=""
tag=""

finish_block() {
    case "$section" in
        "") ;;
        "private assets")
            if [ -z "$ONLY" ] || [ "$ONLY" = assets ]; then
                if [ -z "$platform" ] || [ -z "$tag" ]; then
                    echo "error: downloads.lock: [private assets] needs platform and tag" >&2
                    exit 1
                fi
                fetch_assets "$platform" "$tag"
            fi
            ;;
        "private payment providers")
            if [ -z "$ONLY" ] || [ "$ONLY" = providers ]; then
                if [ -z "$tag" ]; then
                    echo "error: downloads.lock: [private payment providers] needs a tag" >&2
                    exit 1
                fi
                fetch_providers "$tag"
            fi
            ;;
        *)
            if [ -n "$block_target" ] && [ "$block_target" != "$FETCH_TARGET" ]; then
                :
            elif { [ -z "$ONLY" ] || [ "$ONLY" = files ]; } && [ -n "$unpack" ]; then
                if [ -z "$url" ] || [ -z "$sha256" ]; then
                    echo "error: downloads.lock: [$section] needs url and sha256" >&2
                    exit 1
                fi
                fetch_archive "$sha256" "$url" "$unpack"
            elif [ -z "$ONLY" ] || [ "$ONLY" = files ]; then
                if [ -z "$url" ] || [ -z "$sha256" ] || [ -z "$destinations" ]; then
                    echo "error: downloads.lock: [$section] needs url, sha256 and at least one to" >&2
                    exit 1
                fi
                # shellcheck disable=SC2086  # the destinations are separate words on purpose
                fetch_file "$sha256" "$url" $destinations
            fi
            ;;
    esac
    url=""
    sha256=""
    destinations=""
    unpack=""
    block_target=""
    platform=""
    tag=""
}

trimmed() {
    printf '%s' "$1" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'
}

while IFS= read -r line || [ -n "$line" ]; do
    line="$(trimmed "$line")"
    case "$line" in
        "" | "#"*) continue ;;
        "["*"]")
            finish_block
            section="$(trimmed "$(printf '%s' "$line" | sed -e 's/^\[//' -e 's/\]$//')")"
            continue
            ;;
    esac

    key="$(trimmed "${line%%=*}")"
    value="$(trimmed "${line#*=}")"
    case "$key" in
        url) url="$value" ;;
        sha256) sha256="$value" ;;
        to) destinations="$destinations $value" ;;
        unpack) unpack="$value" ;;
        target) block_target="$value" ;;
        platform) platform="$value" ;;
        tag) tag="$value" ;;
        what | source | licence) ;;
        *)
            echo "error: downloads.lock: unknown key '$key' in [$section]" >&2
            exit 1
            ;;
    esac
done < "$LOCK"
finish_block
