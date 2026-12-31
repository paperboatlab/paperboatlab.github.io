#!/usr/bin/env bash
# film.sh [<film>...]: records the films named (all without a name) into home/media/. In a shell that sourced a test
# copy's env.sh (README.md). One run at a time in a copy: it stops every session there.
set -euo pipefail
: "${PBD:?first: . <docs-next-env>/copies/<name>/env.sh}"
exec 8> "$PBD/films.lock"
flock 8
SITE_SCRIPT=${SITE_SCRIPT:-films/film.mjs} exec bash "$(cd "$(dirname "$0")" && pwd)/../take.sh" "$@"
