#!/bin/sh
# Only foreground start; no account signup, public bind, proxy install or spend.
set -eu
umask 077
: "${STUDIO_DATA_DIR:?Set an existing 0700 independent data directory}"
: "${STUDIO_ORIGIN:?Set the exact authorized private HTTPS origin}"
STUDIO_PORT=${STUDIO_PORT:-18641}
HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec python3 -B "$HERE/src/studio.py" --workspace "$STUDIO_DATA_DIR" serve-private --origin "$STUDIO_ORIGIN" --port "$STUDIO_PORT"

