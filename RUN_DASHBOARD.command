#!/bin/bash
set -e
cd "$(dirname "$0")"
PYTHON=python3
if [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
exec "$PYTHON" -m streamlit run app.py --server.address 127.0.0.1 "$@"
