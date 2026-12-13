#!/usr/bin/env bash
# Run the regression tests. The dataset directory is read from ORCHESTRATE_DATASET,
# or from ../dataset next to this code/ directory (the layout of the official repository).
set -u
cd "$(dirname "$0")" || exit 1
export ORCHESTRATE_DATASET="${ORCHESTRATE_DATASET:-$(cd .. && pwd)/dataset}"
python3 -m unittest discover -s tests -v 2>&1 | tail -n 60
