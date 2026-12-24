#!/bin/sh
# Rebuild "Buddy.app" from src/ (personal use on this Mac only). Made from Freefall.
# Buddy itself is in Applications, where macOS lists it; a link to it is next to src/.
# The old app is kept there as "Buddy (previous).app".
set -eu
ROOT="$(cd "$(dirname "$0")" && pwd)"
SRC="$ROOT/src"; APPS="${BUDDY_APPS:-/Applications}"  # BUDDY_APPS: only for trying the setup
[ -w "$APPS" ] || { APPS="$HOME/Applications"; mkdir -p "$APPS"; }
APP="$APPS/Buddy.app"; LINK="$ROOT/Buddy.app"; NEW="$ROOT/.build-new.app"; OLD="$ROOT/Buddy (previous).app"
export DEVELOPER_DIR=/Library/Developer/CommandLineTools
for a in "$APP" "$LINK"; do
  if pgrep -f "$a/Contents/MacOS/Freefall" >/dev/null; then echo "Quit Buddy first."; exit 1; fi
done
# The app to start from: the one in Applications or, for a first install and from
# before Buddy moved there, the one next to src/.
HAVE="$APP"; if [ -L "$APP" ] || [ ! -d "$APP" ]; then HAVE="$LINK"; fi
case "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$HAVE/Contents/Info.plist" 2>/dev/null)" in
  ai.freefall.*) ;;
  *) echo "$HAVE is not Buddy. Rename it, then run this again."; exit 1 ;;
esac

# With Apple's developer tools: build from the code, and keep the result as the
# ready-built copy. Without them: use that copy, if it was built from this code.
PRE="$SRC/personal/prebuilt"; HASH="$(sh "$SRC/personal/source-hash.sh")"
cd "$SRC/app"
if [ -x "$DEVELOPER_DIR/usr/bin/swift" ] && [ "${BUDDY_PREBUILT:-}" != 1 ]; then
  /usr/bin/xcrun swift build -c release --product FreefallApp
  EXE="$(/usr/bin/xcrun swift build -c release --show-bin-path)/FreefallApp"
  mkdir -p "$PRE"; cp "$EXE" "$PRE/Buddy"; echo "$HASH" > "$PRE/SOURCE"
else
  if [ ! -f "$PRE/Buddy" ] || [ "$(cat "$PRE/SOURCE" 2>/dev/null)" != "$HASH" ]; then
    echo "No ready-built Buddy for this code. Install Apple's developer tools (xcode-select --install), then run this again."; exit 1
  fi
  EXE="$PRE/Buddy"; echo "Using the ready-built Buddy (no developer tools needed)"
fi

rm -rf "$NEW"
ditto "$HAVE" "$NEW"
cp "$EXE" "$NEW/Contents/MacOS/Freefall"
SITE="$NEW/Contents/Resources/brain/python/lib/python3.13/site-packages"
rsync -a --delete --exclude __pycache__ "$SRC/src/freefall/" "$SITE/freefall/"
# Presentations: python-pptx (MIT), lxml (BSD), XlsxWriter (BSD).
VENDOR="$ROOT/vendor"; [ -d "$VENDOR" ] || VENDOR="$SRC/personal/vendor"  # a fresh copy uses the one saved in the repo
for p in pptx lxml xlsxwriter; do rsync -a --delete --exclude __pycache__ "$VENDOR/$p/" "$SITE/$p/"; done
find "$SITE/lxml" -name '*.so' -exec codesign --force --sign - {} +
"$NEW/Contents/Resources/brain/python/bin/python3" -I -m compileall -q -f --invalidation-mode unchecked-hash "$SITE/freefall"

# The name, and what macOS shows when it asks for a permission. Buddy has its own
# bundle id, always the same: its permissions and settings survive a rebuild and a new
# install, and it shares none with the original Freefall. (BUDDY_ID: only for trying the setup.)
P="$NEW/Contents/Info.plist"; set_plist() { /usr/libexec/PlistBuddy -c "Set :$1 $2" "$P" 2>/dev/null || /usr/libexec/PlistBuddy -c "Add :$1 string $2" "$P"; }
set_plist CFBundleIdentifier "${BUDDY_ID:-ai.freefall.personal}"
set_plist CFBundleName Buddy
set_plist CFBundleDisplayName Buddy
set_plist NSHumanReadableCopyright "Made from Freefall, MIT License, Copyright (c) 2026 Freefall contributors"
set_plist NSAccessibilityUsageDescription "Buddy uses Accessibility to press buttons and type in apps for you, and to stop the moment you touch the mouse or keyboard."
set_plist NSAppleEventsUsageDescription "Buddy uses Apple Events to control apps on your Mac when you ask it to."
set_plist NSScreenCaptureUsageDescription "Buddy looks at your screen so it can see what you ask about and check its own work."
set_plist NSMicrophoneUsageDescription "Buddy listens while you hold the talk key, and for Hey Buddy while hands-free is on. Hands-free speech is turned into text on this Mac."
# macOS slows down apps without a window (App Nap); this one listens all the time.
/usr/libexec/PlistBuddy -c "Set :NSAppSleepDisabled true" "$P" 2>/dev/null || /usr/libexec/PlistBuddy -c "Add :NSAppSleepDisabled bool true" "$P"
cp "$SRC/LICENSE" "$NEW/Contents/Resources/LICENSE-Freefall.txt"

ENTS="$(mktemp)"
/usr/libexec/PlistBuddy -c "Add :com.apple.security.cs.disable-library-validation bool true" -c "Add :com.apple.security.device.audio-input bool true" "$ENTS.plist" >/dev/null
codesign --force --sign - --options runtime --entitlements "$ENTS.plist" "$NEW/Contents/Resources/brain/python/bin/python3.13"
rm -f "$ENTS" "$ENTS.plist"

# A fixed local identity (app/scripts/local-identity.sh), so macOS keeps the
# app's permissions. Its keychain is on the search list only while signing.
OLD_KCS="$(security list-keychains -d user | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//')"
set_kcs() { set --; while IFS= read -r k; do [ -n "$k" ] && set -- "$@" "$k"; done; security list-keychains -d user -s "$@"; }
trap 'printf "%s\n" "$OLD_KCS" | set_kcs' EXIT
ID="$(scripts/local-identity.sh)"
KC="$HOME/Library/Keychains/freefall-signing.keychain-db"
printf '%s\n%s\n' "$OLD_KCS" "$KC" | set_kcs
codesign --force --keychain "$KC" --sign "$ID" --timestamp=none --options runtime \
  --entitlements "$SRC/app/Resources/Freefall.entitlements" "$NEW"
codesign --verify --deep --strict "$NEW"

rm -rf "$OLD"
mv "$HAVE" "$OLD"
[ ! -L "$APP" ] || rm "$APP"
mv "$NEW" "$APP"
ln -sfn "$APP" "$LINK"
echo "Built $APP"
