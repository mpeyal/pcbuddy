#!/bin/sh
# Restart Buddy after a rebuild.
P='Buddy.app/Contents/MacOS/Freefall'
pkill -TERM -f "$P"; for i in $(seq 1 10); do pgrep -f "$P" >/dev/null || break; sleep 1; done
"$(dirname "$0")/build.sh" > "$1" 2>&1; echo "build $?"; open "$(dirname "$0")/Buddy.app"; sleep 8
