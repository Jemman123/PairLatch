#!/bin/sh
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d "$PWD/build/check.XXXXXXXX")
mkdir "$tmp/volume" "$tmp/Applications" "$tmp/exchange"
printf 'synthetic file\n' > "$tmp/exchange/preserve.txt"
hdiutil attach -readonly -nobrowse -mountpoint "$tmp/volume" build/PairLatch-macOS.dmg
trap 'hdiutil detach "$tmp/volume"' EXIT
app="$tmp/Applications/PairLatch.app"
ditto "$tmp/volume/PairLatch.app" "$app"
codesign --verify --strict "$app"
cmp restricted_sftp.py "$app/Contents/Resources/restricted_sftp.py"
cmp ../windows/requirements.txt "$app/Contents/Resources/restricted-sftp-requirements.txt"
cmp ../windows/update.py "$app/Contents/Resources/update.py"
"$app/Contents/MacOS/PairLatch" --self-test
# Simulate replacing an older bundle while the exchange is outside Applications.
mv "$app" "$tmp/previous.app"
ditto "$tmp/volume/PairLatch.app" "$app"
"$app/Contents/MacOS/PairLatch" --self-test
mv "$app" "$tmp/removed.app"
test ! -e "$app"
test "$(cat "$tmp/exchange/preserve.txt")" = "synthetic file"
