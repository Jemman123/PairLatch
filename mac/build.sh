#!/bin/sh
set -eu
cd "$(dirname "$0")"
app=build/PairLatch.app
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build/PairLatch.iconset
cp Info.plist "$app/Contents/"
xcrun swift logo.swift build/PairLatch.iconset
iconutil -c icns build/PairLatch.iconset -o "$app/Contents/Resources/PairLatch.icns"
xcrun swiftc -swift-version 5 -O -target "$(uname -m)-apple-macosx14.0" PairLatch.swift Setup.swift -o "$app/Contents/MacOS/PairLatch"
codesign --force -s - "$app"
"$app/Contents/MacOS/PairLatch" --self-test
