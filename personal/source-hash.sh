#!/bin/sh
# One checksum of the app's code (everything the Swift build reads), the same in
# a git checkout and in a ZIP from GitHub. Used to check that the ready-built
# Buddy in personal/prebuilt was built from exactly this code.
cd "$(dirname "$0")/../app" || exit 1
find . \( -path ./.build -o -path ./.swiftpm -o -path ./Tests -o -name .DS_Store \) -prune -o -type f -print0 \
  | LC_ALL=C sort -z | xargs -0 shasum -a 256 | shasum -a 256 | cut -d' ' -f1
