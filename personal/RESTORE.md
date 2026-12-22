# Reinstall Buddy (on this Mac again, or a new Mac)

This repository is private: it is Buddy as it runs on my own Mac, including the
option that uses my own Claude Code login. Do not make it public or share it.
(The version without that option is the branch `public`.)

Needs: a Mac with an Apple chip, macOS 14 or later, and about 15 minutes.

1. Apple's developer tools, in Terminal:

       xcode-select --install

2. Claude Code, signed in with my own account: install it from
   https://claude.com/claude-code, then run `claude` once and sign in.

3. Download Freefall 0.3.0 for macOS (the `Freefall-macOS.dmg` file) from
   https://github.com/walidboulanouar/freefall/releases and open the DMG.
   Buddy is built on top of it.

4. In Terminal (GitHub asks for my login, or use GitHub Desktop):

       mkdir -p ~/freefall-personal && cd ~/freefall-personal
       git clone https://github.com/mpeyal/pcbuddy.git src
       cp src/personal/build.sh src/personal/quick.sh .
       ditto "/Volumes/Freefall/Freefall.app" Buddy.app
       ln -sf ~/freefall-personal/Buddy.app /Applications/Buddy.app
       ./quick.sh build.log

   (If the DMG has another name under /Volumes, use that path in the ditto line.)

5. Buddy opens. Give it what macOS asks for: Accessibility, Screen Recording and
   Microphone (System Settings > Privacy & Security). Then in Buddy's Settings:
   Models > "Use my Claude plan" on, and Voice > Hands-free on.
   The speech model downloads by itself the first time (about 240 MB).

6. Say "Hey Buddy".

Not in this repository: Buddy's memory and learned recipes (`~/.freefall/`) and
task history. To keep them, copy the folder `~/.freefall` to the new Mac.
