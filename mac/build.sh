#!/bin/sh
set -eu
cd "$(dirname "$0")"
app=build/PairLatch.app
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build/PairLatch.iconset
cp Info.plist "$app/Contents/"
xcrun swift logo.swift build/PairLatch.iconset
iconutil -c icns build/PairLatch.iconset -o "$app/Contents/Resources/PairLatch.icns"
if [ "${PAIRLATCH_UNIVERSAL:-0}" = 1 ]; then
  for arch in arm64 x86_64; do
    xcrun swiftc -swift-version 5 -O -target "$arch-apple-macosx14.0" PairLatch.swift Setup.swift -o "build/PairLatch-$arch"
  done
  xcrun lipo -create build/PairLatch-arm64 build/PairLatch-x86_64 -output "$app/Contents/MacOS/PairLatch"
else
  xcrun swiftc -swift-version 5 -O -target "$(uname -m)-apple-macosx14.0" PairLatch.swift Setup.swift -o "$app/Contents/MacOS/PairLatch"
fi
mkdir -p "$app/Contents/Resources/Agent"
for file in agent.py automation.py codex_bridge.py consent.py pair_mailbox.py requirements-agent.txt; do
  cp "../windows/$file" "$app/Contents/Resources/Agent/"
done
cp ../LICENSE "$app/Contents/Resources/"
cp restricted_sftp.py "$app/Contents/Resources/"
cp ../windows/requirements.txt "$app/Contents/Resources/restricted-sftp-requirements.txt"
cp ../windows/update.py "$app/Contents/Resources/"
codesign --force -s "${PAIRLATCH_SIGN_IDENTITY:--}" "$app"
"$app/Contents/MacOS/PairLatch" --self-test
