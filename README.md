# Buddy

A hands-free voice assistant for your Mac. Say **"Hey Buddy"** once, then just talk:
it opens and arranges apps, changes settings, sets timers, types and builds slides,
and shows **Done** or **Not done** when it finishes. It thinks with Claude, through
your own signed-in Claude Code.

> **Private.** This is my own copy. It uses my Claude plan, which Anthropic allows
> only for my own use, so do not make this repository public or share the app.
> A version without that option is in the branch `public`.

**Credit:** Buddy is built on [Freefall](https://github.com/walidboulanouar/freefall),
an open-source Mac voice agent (MIT License, Copyright (c) 2026 Freefall contributors,
see [LICENSE](LICENSE)). Buddy is not made or supported by the Freefall authors.

---

## What you need

- A Mac with an Apple chip (M1 or later), macOS 14 or later. 8 GB of memory is enough.
- About 5 GB of free space (Apple's developer tools take about 2 GB).
- A Claude Pro or Max plan.
- About 20 minutes, mostly waiting for downloads.

## Install Buddy (first time, new Mac, or after deleting it)

All commands go in **Terminal** (press Command + Space, type *Terminal*, press Return).
Paste one command at a time and press Return.

### 1. Apple's developer tools

    xcode-select --install

A window opens: click **Install** and wait until it says the software was installed.
(If it says the tools are already installed, that's fine.)

### 2. Claude Code, signed in

    curl -fsSL https://claude.ai/install.sh | bash

Then close Terminal, open it again, and run:

    claude

Sign in with **your own** Claude account in the browser window that opens. When Claude
Code is ready, type `/exit` and press Return.

### 3. Buddy's code

1. On github.com, signed in as **mpeyal**, open this repository.
2. Click the green **Code** button, then **Download ZIP**.
3. In Terminal:

       mkdir -p ~/freefall-personal
       cd ~/Downloads && [ -d pcbuddy-main ] || ditto -x -k pcbuddy-main.zip .
       mv ~/Downloads/pcbuddy-main ~/freefall-personal/src

   (Safari unzips downloads by itself; the second line handles both cases.)

### 4. Freefall 0.3.0, the base Buddy is built on

1. Download **Freefall-macOS.dmg** (139 MB) from the v0.3.0 release:
   https://github.com/walidboulanouar/freefall/releases/tag/v0.3.0
2. Open it and drag **Freefall** into **Applications**.

Use version **0.3.0**, not a newer one: Buddy's changes are made for that version.

### 5. Build and start Buddy

    sh ~/freefall-personal/src/personal/setup.sh

It checks everything, builds Buddy (about 2 minutes), puts it in Applications and starts it.
If something is missing it stops and says what to do; fix that and run the same command again.

### 6. Allow what macOS asks for

macOS asks for three permissions. Click **Allow**, or turn **Buddy** on in
System Settings → Privacy & Security:

- **Accessibility**: to click and type for you
- **Screen & System Audio Recording**: to see the screen
- **Microphone**: to hear you

After turning on Screen Recording, macOS may ask to quit and reopen Buddy: say yes.

### 7. Claude is already chosen

Buddy starts on Claude, using the Claude Code login from step 2: no other sign-in.
On the first start, go through the short setup and click **Continue**. Hands-free
listening is already on.

To use another model later: click Buddy's icon in the menu bar → **Settings** (gear) →
**Models**.

### 8. Try it

Say **"Hey Buddy, open Safari"**. The first answer after starting takes a few seconds
longer while the speech model loads; it downloads by itself the first time (about 240 MB).

---

## Using Buddy

- **Wake it:** "Hey Buddy" (or "Hey Freefall"). After that, keep talking without the name.
- **Stop a task:** "stop". **Put it to sleep:** "stop" again, or "quit".
- **Questions:** when Buddy asks before something risky, answer "yes", "no" or "press it".
- **Without voice:** hold **Control + Space** while you speak.

Things it does at once, without waiting for Claude:

| Say | |
|---|---|
| "open Safari", "open YouTube" | apps and websites |
| "close Firefox", "close this window" | quits the app or closes the window |
| "minimize Safari", "maximize it", "make it full screen", "exit full screen" | windows |
| "put Word on the left", "hide Safari", "show the desktop", "bring it back" | |
| "volume up", "mute", "brightness 50" | sound and screen |
| "set a timer for 10 minutes", "set an alarm for 7:30", "start the stopwatch" | Clock |

Anything else goes to Claude, for example "write a paragraph about solar energy in Word",
"make a presentation about my research", or "play a slideshow of my Pictures folder".

**Good to know:** Buddy can't work while the Mac is locked or asleep. It never answers
macOS permission boxes or types passwords; those are yours.

---

## Keeping it up to date

After changing Buddy, back it up to this repository with (or ask Claude Code to "back up Buddy"):

    ~/freefall-personal/upload.sh

(It uses an upload key that exists only on that Mac. On a new Mac, ask Claude Code to set up
a new upload key for this repository.)

To keep Buddy's memory and learned shortcuts when moving to a new Mac, copy the folder
`~/.freefall` from the old Mac to the new one before step 5.

## If something goes wrong

| Problem | Fix |
|---|---|
| It doesn't hear "Hey Buddy" | Check System Settings → Privacy & Security → Microphone: Buddy on. Speak a bit closer; say "Hey Buddy" as one phrase. |
| "Claude Code not found" or "signed out" | Run `claude` in Terminal and sign in, then in Settings → Models click **Check again**. |
| It can see but can't click | Accessibility: turn Buddy off and on again in Privacy & Security. |
| Setup says "Quit Buddy first" | Quit Buddy from its menu-bar icon, then run step 5 again. |
| The build failed | The report is in `~/freefall-personal/build.log`. Run step 5 again; ask Claude Code to read the log if it fails twice. |

## Removing Buddy

Quit Buddy, then in Terminal:

    rm /Applications/Buddy.app
    rm -rf ~/freefall-personal ~/.freefall

Then turn Buddy off (or remove it with **−**) in System Settings → Privacy & Security
under Accessibility, Screen Recording and Microphone.
