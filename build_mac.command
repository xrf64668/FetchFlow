#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .build-venv
source .build-venv/bin/activate
python -m pip install -r requirements-build.txt
python build/package.py
echo "DMG created in release/"
