#!/usr/bin/env bash
# take.sh [<app>/<picture>...]: takes the pictures named (all without a name) into pages/. In a shell that sourced a test
# copy's env.sh (README.md). The run gets a machine name of its own, so yours shows in
# no picture; whoever a hub names as its author is in the project's own settings (Mei).
set -euo pipefail
: "${PBD_ENV:?first: . <docs-next-env>/copies/<name>/env.sh}"
here=$(cd "$(dirname "$0")" && pwd)
exec "$PBD_ENV/bin/inhome" unshare -u sh -c 'hostname bench; exec "$@"' sh node "$here/${SITE_SCRIPT:-take.mjs}" "$@"
