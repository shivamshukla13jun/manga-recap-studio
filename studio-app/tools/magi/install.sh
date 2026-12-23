#!/bin/sh
# Install Magi v2 outside Recap Studio, as its own project:
#     ./install.sh [--dir ~/magi] [--device cuda]
# Any Python 3.11+ on PATH works — the Magi environment it builds is separate from everything.
exec python3 "$(dirname "$0")/install.py" "$@"
