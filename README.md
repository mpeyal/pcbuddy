# Buddy

A hands-free voice assistant for your Mac. Say **"Hey Buddy"** once, then just talk:
it opens and arranges apps, changes settings, sets timers, types and builds slides,
and shows **Done** or **Not done** when it finishes. It thinks with Claude, through
your own signed-in Claude Code.

> **Private.** This is my own copy. It uses my Claude plan, which Anthropic allows
> only for my own use, so do not make this repository public or share the app.

**Credit:** Buddy is built on [Freefall](https://github.com/walidboulanouar/freefall),
an open-source Mac voice agent (MIT License, Copyright (c) 2026 Freefall contributors,
see [LICENSE](LICENSE)). Buddy is not made or supported by the Freefall authors.

---

## What you need

- A Mac with an Apple chip (M1 or later), macOS 14 or later. 8 GB of memory is enough.
- About 5 GB of free space, and an internet connection.
- A Claude Pro or Max plan.
- About 10 minutes.

Everything else is in this repository: a ready-built Buddy (`personal/prebuilt`, checked against
the code before use) and the original Freefall 0.3.0 app it is built on (`personal/base`,
unchanged, checked against its official checksum). Apple's developer tools are not needed.

## Install Buddy (new Mac, or after deleting it)

### 1. Download

On github.com, signed in as **mpeyal**, open this repository, click the green **Code**
button, then **Download ZIP** (about 110 MB).

### 2. One command

Open **Terminal** (Command + Space, type *Terminal*, press Return), paste this line and
press Return:

    cd ~/Downloads && { [ -d pcbuddy-main ] || ditto -x -k pcbuddy-main.zip .; } && sh pcbuddy-main/personal/setup.sh

It does everything, step by step, and says what it is doing:

- **Claude Code:** installed with Anthropic's installer. When a browser page opens,
  sign in with **your own** Claude account.
- **Buddy:** puts the code in `~/freefall-personal`, unpacks Freefall 0.3.0, puts the ready-built
  Buddy in it, downloads the speech model that hears you (about 240 MB, it runs on this
  Mac), puts Buddy in Applications, turns hands-free on, and starts it.
  Claude is already chosen; there is no other sign-in.

If something goes wrong it stops and says what to do; then run the same line again.
Afterwards you can delete `pcbuddy-main` and the ZIP from Downloads.

### 3. Allow what macOS asks for

Click **Allow**, or turn **Buddy** on in System Settings → Privacy & Security:

- **Accessibility**: to click and type for you
- **Screen & System Audio Recording**: to see the screen
- **Microphone**: to hear you

After turning on Screen Recording, macOS may ask to quit and reopen Buddy: say yes.
On the first start, go through Buddy's short setup and click **Continue**.

### 4. Try it

Say **"Hey Buddy, open Safari"**.

To use another model later: Buddy's icon in the menu bar → **Settings** (gear) → **Models**.

**To repair or rebuild** on a Mac where Buddy is already set up, run:

    sh ~/freefall-personal/src/personal/setup.sh

---

## Using Buddy

- **Wake it:** "Hey Buddy" (or "Hey Freefall"). After that, keep talking without the name.
- **Stop a task:** "stop". **Put it to sleep:** "stop" again, or "quit".
- **Questions:** when Buddy asks before something risky, answer "yes", "no" or "press it".
- **Without voice:** hold **Control + Space** while you speak.
- **Buddy's panel** (top right) closes by itself after 10 seconds, unless you are using it.

Things it does at once, without waiting for Claude:

| Say | |
|---|---|
| "open Safari", "open YouTube" | apps and websites |
| "close Firefox", "close this window" | quits the app or closes the window |
| "minimize Safari", "maximize it", "make it full screen", "exit full screen" | windows |
| "put Word on the left", "hide Safari", "show the desktop", "bring it back" | |
| "close all the apps", "quit Grammarly from the menu bar" | Finder and Terminal stay open; an app with unsaved work asks you first |
| "add Safari to the dock", "remove Maps from the dock", "open Notes from the dock" | the Dock |
| "install ParrotReady", "install the app I just downloaded" | from its setup file (.dmg or .pkg) in Downloads or on the desktop. Only apps that Apple's own check accepts; a password or a licence stays yours |
| "eject all setup files", "eject all unnecessary files", "eject ParrotReady" | closes the setup disks on the desktop; USB drives, disks in use and the `.dmg` files stay |
| "volume up", "mute", "brightness 50" | sound and screen |
| "set a timer for 10 minutes", "set an alarm for 7:30", "start the stopwatch", "open my alarms", "stop ringing" | Clock. A timer that ends rings for two seconds, then stops by itself; an alarm rings until you stop it |

Anything else goes to Claude, for example "write a paragraph about solar energy in Word",
"make a presentation about my research", or "play a slideshow of my Pictures folder".

In PowerPoint you can watch your slides being made: the presentation opens after a few
seconds, four coloured cursors type the words of every slide, each drawing appears when it
is done, and then the finished file takes its place. A one-page slide ("make a slide about
how to make a cup of coffee") gets drawn pictures for every step. macOS asks once whether
Buddy may control PowerPoint; without that, or when anything goes wrong, the finished file
just opens.

**Long texts:** "write a 1000 word essay about rainbows, with the important equations". Buddy
plans the parts, then four writers work at the same time, each on a part of its own. You
watch them type in Word with four coloured cursors; equations are real Word equations. The
finished file is saved in Downloads. A text for another place ("in my notes", "here") is
typed the usual way. Buddy does not make up sources: where one belongs it
writes [add source].

**Google Docs and Google Slides:** "make a Google Slides presentation about tea" or "write an
essay about rivers in Google Docs". When the file is finished, Buddy puts it into Google with
Firefox, where you are signed in, and four coloured cursors type the texts there. This uses
your real mouse and takes about a minute for seven slides, and about a minute for 650 words;
when you move the mouse, Buddy waits until you are done. If the typing does not work, the
complete file goes in instead. There is always a copy in Downloads.

**Good to know:** Buddy can't work while the Mac is locked or asleep. It never answers
macOS permission boxes or types passwords; those are yours.

---

## Changing Buddy's code

Changing the code needs Apple's developer tools (about 2 GB): run `xcode-select --install`
once. Then `~/freefall-personal/quick.sh ~/freefall-personal/build.log` rebuilds and restarts
Buddy. (If the code no longer matches the ready-built Buddy and the tools are missing, the
setup installs them by itself.)

## Keeping it up to date

After changing Buddy, rebuild it (above), then back it up to this repository with (or ask Claude Code to "back up Buddy"):

    ~/freefall-personal/upload.sh

(It uses an upload key that exists only on that Mac. On a new Mac, ask Claude Code to set up
a new upload key for this repository.)

To keep Buddy's memory and learned shortcuts when moving to a new Mac, copy the folder
`~/.freefall` from the old Mac to the new one before step 2.

## If something goes wrong

| Problem | Fix |
|---|---|
| It doesn't hear "Hey Buddy" | Check System Settings → Privacy & Security → Microphone: Buddy on. Speak a bit closer; say "Hey Buddy" as one phrase. |
| "Claude Code not found" or "signed out" | Run `claude` in Terminal and sign in, then in Settings → Models click **Check again**. |
| It can see but can't click | Accessibility: turn Buddy off and on again in Privacy & Security. |
| Setup says "already exists" | Buddy's folder is already on this Mac. To repair, run the repair command above instead. |
| The build failed | The report is in `~/freefall-personal/build.log`. Run the setup again; ask Claude Code to read the log if it fails twice. |

## Removing Buddy

Quit Buddy, then in Terminal:

    rm -rf /Applications/Buddy.app ~/freefall-personal ~/.freefall

Then turn Buddy off (or remove it with **−**) in System Settings → Privacy & Security
under Accessibility, Screen Recording and Microphone.
