#!/bin/bash
# Full benchmark run. Regenerates the network config first because the Admin
# keystore filenames change every time the test network is recreated.
#
# Override the config with: BENCH_CONFIG=benchmarks/dryrun.yaml ./run.sh
# Override pair count with:  PAIRS_PER_WORKER=2 ./run.sh

set -e

cd "$(dirname "$0")"

BENCH_CONFIG="${BENCH_CONFIG:-benchmarks/config.yaml}"

./make-network.sh

echo "Running $BENCH_CONFIG (PAIRS_PER_WORKER=${PAIRS_PER_WORKER:-50})"

npx caliper launch manager \
  --caliper-workspace ./ \
  --caliper-networkconfig networks/network.yaml \
  --caliper-benchconfig "$BENCH_CONFIG" \
  --caliper-flow-only-test 2>&1 | tee caliper-run.log
