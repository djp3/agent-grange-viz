#!/bin/bash
# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
# Stop a build whose Python is not the one the app is built with: the same on the Mac and on
# Linux, so that both packages run the same code the same way. Ubuntu 24.04's own python3 is
# 3.12, and a .venv made from it would build without a word.
#   scripts/check_python.sh .venv/bin/python3
# The workflows set up the same one (tests/test_builds.py holds them to it).
set -euo pipefail
BUILD_PYTHON=3.14
PY=${1:?usage: check_python.sh <python>}
HAVE=$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])') \
    || { echo "there is no Python at $PY: make the venv first (DEVELOPMENT.md)" >&2; exit 1; }
if [ "$HAVE" != "$BUILD_PYTHON" ]; then
    echo "the build stops here: the app is built with Python $BUILD_PYTHON, and $PY is $HAVE. Make the venv again:" >&2
    echo "    python$BUILD_PYTHON -m venv --clear .venv        # and install the locks (DEVELOPMENT.md)" >&2
    exit 1
fi
