#!/bin/sh
# Set up Buddy on this Mac in one go (first install, new Mac, or a repair).
# Run it from the downloaded code:  sh ~/freefall-personal/src/personal/setup.sh
# See README.md, "Install Buddy", for the steps before it.
set -u
SRC="$(cd "$(dirname "$0")/.." && pwd)"; ROOT="$(dirname "$SRC")"; APP="$ROOT/Buddy.app"
say() { printf '\n== %s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*"; exit 1; }

say "Checking this Mac"
[ "$(uname -m)" = arm64 ] || stop "Buddy needs a Mac with an Apple chip (M1 or later)."
[ "$(basename "$SRC")" = src ] || stop "The code folder must be called src, inside ~/freefall-personal. It is: $SRC"
xcode-select -p >/dev/null 2>&1 && xcrun --find swift >/dev/null 2>&1 \
  || stop "Apple's developer tools are missing. Run: xcode-select --install   then run this again."
echo "Apple chip, developer tools: ok"
if command -v claude >/dev/null 2>&1 || [ -x "$HOME/.local/bin/claude" ]; then echo "Claude Code: found"
else echo "Claude Code: NOT found. Buddy installs anyway; install Claude Code and sign in before using it (README step 2)."; fi

if [ ! -d "$APP" ]; then
  say "Copying Freefall 0.3.0 as Buddy's base"
  BASE=""
  for f in /Applications/Freefall.app /Volumes/*/Freefall.app; do [ -d "$f" ] && { BASE="$f"; break; }; done
  [ -n "$BASE" ] || stop "Freefall.app not found. Download Freefall-macOS.dmg (v0.3.0), drag Freefall to Applications (README step 4), then run this again."
  V="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$BASE/Contents/Info.plist" 2>/dev/null)"
  [ "$V" = 0.3.0 ] || stop "Found Freefall $V at $BASE. Buddy is built on version 0.3.0: download that one (README step 4)."
  ditto "$BASE" "$APP" || stop "Could not copy $BASE"
  echo "Copied from $BASE"
fi

say "Building Buddy (about 2 minutes)"
cp "$SRC/personal/build.sh" "$SRC/personal/quick.sh" "$ROOT/"
chmod +x "$ROOT/build.sh" "$ROOT/quick.sh"
if pgrep -f "$APP/Contents/MacOS/Freefall" >/dev/null; then
  osascript -e 'quit app "Buddy"' >/dev/null 2>&1; sleep 3
fi
"$ROOT/build.sh" > "$ROOT/build.log" 2>&1 || { tail -15 "$ROOT/build.log"; stop "The build failed. The full report is in $ROOT/build.log"; }
codesign --verify --deep --strict "$APP" || stop "The built app's signature does not check out."
echo "Built $APP"

if [ "${BUDDY_NO_LINK:-}" != 1 ]; then
  say "Putting Buddy in Applications"
  if [ -L /Applications/Buddy.app ] || [ ! -e /Applications/Buddy.app ]; then
    ln -sfn "$APP" /Applications/Buddy.app && echo "/Applications/Buddy.app -> $APP"
  else echo "Another Buddy.app is in Applications; left as it is. Open $APP instead."; fi
fi

mkdir -p "$HOME/.freefall"
[ -f "$HOME/.freefall/handsfree" ] || printf on > "$HOME/.freefall/handsfree"

if [ "${BUDDY_NO_OPEN:-}" != 1 ]; then
  say "Starting Buddy"
  open "$APP"
fi
say "Done. Next: allow what macOS asks for, and turn on \"Use my Claude plan\" (README steps 6 and 7)."
