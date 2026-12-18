#!/bin/sh
set -eu
cd "$(dirname "$0")"
PAIRLATCH_UNIVERSAL=1 sh build.sh
stage=$(mktemp -d "$PWD/build/disk.XXXXXXXX")
cp -R build/PairLatch.app "$stage/"
ln -s /Applications "$stage/Applications"
cp ../INSTALL.md ../LICENSE "$stage/"
xcrun lipo -verify_arch arm64 x86_64 "$stage/PairLatch.app/Contents/MacOS/PairLatch"
codesign --verify --strict "$stage/PairLatch.app"
hdiutil create -srcfolder "$stage" -volname PairLatch -format UDZO build/PairLatch-macOS.dmg
hdiutil verify build/PairLatch-macOS.dmg
