#!/bin/sh
# Set up Buddy on a Mac with one command: first install, a new Mac, or a repair.
# Everything it needs is in this repository, including a ready-built Buddy, except
# Claude Code, which it installs from Anthropic. See README.md.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"              # the code this was run from
ROOT="${BUDDY_ROOT:-$HOME/freefall-personal}"; SRC="$ROOT/src"; APP="$ROOT/Buddy.app"
say() { printf '\n== %s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*"; exit 1; }

say "Checking this Mac"
[ "$(uname -m)" = arm64 ] || stop "Buddy needs a Mac with an Apple chip (M1 or later)."
MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
[ "$MAJOR" -ge 14 ] 2>/dev/null || stop "Buddy needs macOS 14 or later; this Mac has $(sw_vers -productVersion). Update macOS first."
echo "Apple chip, macOS $(sw_vers -productVersion): ok"

# 1. The code goes to ~/freefall-personal/src, then this goes on from there.
if [ "$HERE" != "$SRC" ]; then
  [ -e "$SRC" ] && stop "$SRC already exists. To set up from this download instead, rename that folder, then run this again."
  mkdir -p "$ROOT" && ditto "$HERE" "$SRC" || stop "Could not copy the code to $SRC"
  echo "Code copied to $SRC"
  exec sh "$SRC/personal/setup.sh"
fi
# A browser marks downloaded files; macOS would then refuse the packages Buddy loads.
xattr -dr com.apple.quarantine "$SRC" 2>/dev/null || true

# 2. Apple's developer tools: only when the ready-built Buddy does not match this code.
TOOLS=/Library/Developer/CommandLineTools/usr/bin/swift
if [ -x "$TOOLS" ] && [ "${BUDDY_PREBUILT:-}" != 1 ]; then
  echo "Developer tools: ok"
elif [ -f "$SRC/personal/prebuilt/Buddy" ] && [ "$(cat "$SRC/personal/prebuilt/SOURCE" 2>/dev/null)" = "$(sh "$SRC/personal/source-hash.sh")" ]; then
  echo "Developer tools: not needed (ready-built Buddy matches this code)"
else
  say "Installing Apple's developer tools"
  xcode-select --install >/dev/null 2>&1 || true
  echo "A window opened: click Install and wait. This setup goes on by itself when it is done (10 to 30 minutes)."
  i=0
  until [ -x "$TOOLS" ]; do
    sleep 15; i=$((i + 1)); [ $i -gt 240 ] && stop "The developer tools are still not installed. Run: xcode-select --install   then run this again."
  done
  echo "Developer tools: ok"
fi

# 3. Claude Code, signed in with your own account (Buddy thinks through it).
CLAUDE="$(command -v claude 2>/dev/null || true)"
[ -z "$CLAUDE" ] && [ -x "$HOME/.local/bin/claude" ] && CLAUDE="$HOME/.local/bin/claude"
if [ -z "$CLAUDE" ]; then
  say "Installing Claude Code (Anthropic's installer)"
  curl -fsSL https://claude.ai/install.sh | bash || stop "Claude Code did not install. Check the internet connection and run this again."
  CLAUDE="$HOME/.local/bin/claude"; [ -x "$CLAUDE" ] || CLAUDE="$(command -v claude 2>/dev/null || true)"
  [ -n "$CLAUDE" ] || stop "Claude Code installed, but it was not found. Open a new Terminal window and run this again."
fi
if ! "$CLAUDE" auth status --json 2>/dev/null | grep -q '"loggedIn": *true'; then
  say "Sign in to Claude"
  echo "A browser page opens: sign in with your own Claude account and allow it."
  "$CLAUDE" auth login || stop "The sign-in did not finish. Run this again."
fi
echo "Claude Code: signed in"

# 4. Freefall 0.3.0, the app Buddy is built on (saved in personal/base).
if [ ! -d "$APP" ]; then
  say "Unpacking Freefall 0.3.0, Buddy's base"
  T="$(mktemp -d)"; cat "$SRC"/personal/base/Freefall-macOS.dmg.part-* > "$T/f.dmg" || stop "The saved Freefall download is missing."
  [ "$(shasum -a 256 "$T/f.dmg" | cut -d' ' -f1)" = "$(cat "$SRC/personal/base/SHA256")" ] || stop "The saved Freefall download is damaged. Download the code again."
  mkdir "$T/mnt"; hdiutil attach -nobrowse -readonly -mountpoint "$T/mnt" "$T/f.dmg" >/dev/null || stop "Could not open the Freefall download."
  ditto "$T/mnt/Freefall.app" "$APP"; ok=$?
  hdiutil detach "$T/mnt" >/dev/null 2>&1; rm -rf "$T"
  [ $ok = 0 ] || stop "Could not copy Freefall.app"
  echo "Freefall $(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist") copied"
fi

# 5. Build Buddy.
say "Building Buddy (about 2 minutes)"
cp "$SRC/personal/build.sh" "$SRC/personal/quick.sh" "$ROOT/" && chmod +x "$ROOT/build.sh" "$ROOT/quick.sh"
if pgrep -f "$APP/Contents/MacOS/Freefall" >/dev/null; then osascript -e 'quit app "Buddy"' >/dev/null 2>&1; sleep 3; fi
"$ROOT/build.sh" > "$ROOT/build.log" 2>&1 || { tail -15 "$ROOT/build.log"; stop "The build failed. The full report is in $ROOT/build.log"; }
codesign --verify --deep --strict "$APP" || stop "The built app's signature does not check out."
echo "Built $APP"

# 6. Applications, hands-free on, start.
if [ "${BUDDY_NO_LINK:-}" != 1 ]; then
  if [ -L /Applications/Buddy.app ] || [ ! -e /Applications/Buddy.app ]; then
    ln -sfn "$APP" /Applications/Buddy.app && echo "In Applications: Buddy"
  else echo "Another Buddy.app is in Applications; left as it is. Open $APP instead."; fi
fi
mkdir -p "$HOME/.freefall"; [ -f "$HOME/.freefall/handsfree" ] || printf on > "$HOME/.freefall/handsfree"
[ "${BUDDY_NO_OPEN:-}" = 1 ] || open "$APP"
say "Done. Allow what macOS asks for (Accessibility, Screen Recording, Microphone), then say \"Hey Buddy\"."
