#!/usr/bin/env bash
# R2 in one command (docs/experiments.md §17): regenerate a mini D1 with the pinned ORFS image,
# compare it with D1, freeze it as a dataset and run E1 on it.
#
# Usage: scripts/reproduce_mini_d1.sh [work dir, default workspace/mini_d1]
# Needs: a running Docker daemon with the ORFS image below, GNU time, and the package installed
# (pip install -e . or -r requirements.lock). Takes about 10 minutes plus about 4 for E1.
set -euo pipefail
cd "$(dirname "$0")/.."
WORK=${1:-workspace/mini_d1}
[[ "$WORK" =~ ^[A-Za-z0-9_./-]+$ ]] || { echo "bad work dir"; exit 2; }
export SILICONAI_HOME="$WORK"
export SILICONAI_ORFS_IMAGE="openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09"
docker info --format '{{.ServerVersion}}' >/dev/null
mkdir -p "$WORK"
# --no-warmup: R2 ran before the sweep warm-up became the default (L3, docs/experiments.md §20).
# Keep the procedure as R2 ran it.
siliconai sweep sweeps/d1_mini.yaml --budget-min 60 --no-warmup
siliconai export --out "$WORK/registry"
python scripts/compare_mini_d1.py --new "$WORK/registry" --out "$WORK/r2_comparison.json"
python scripts/build_dataset.py --out "$WORK/mini_d1.parquet" --tool-image "$SILICONAI_ORFS_IMAGE"
python scripts/run_experiments.py --data "$WORK/mini_d1.parquet" --only e1 --out-dir "$WORK/experiments"
echo "R2 outputs in $WORK: r2_comparison.json, mini_d1.parquet, experiments/"
