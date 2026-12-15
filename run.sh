#!/bin/sh
set -e
python3 -m pytest -q tests/test_events.py
python3 -m edc.fetch 500
python3 -m edc.run
python3 -m pytest -q tests
