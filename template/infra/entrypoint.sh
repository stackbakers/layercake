#!/bin/sh
set -eu
if [ -f /opt/personal/activate.py ]; then python3 /opt/personal/activate.py; fi
exec "$@"
