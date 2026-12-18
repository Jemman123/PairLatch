#!/bin/sh
set -eu
cd "$(dirname "$0")"
sh build.sh
printf '%s\n' 'Open mac/build/PairLatch.app and choose Setup and diagnostics.'
