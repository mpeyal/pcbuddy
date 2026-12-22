# Buddy

Buddy is a personal build of [Freefall](https://github.com/walidboulanouar/freefall)
(MIT License, Copyright (c) 2026 Freefall contributors; see `LICENSE`).
It is not made or supported by the Freefall authors.

What it adds:

- "Hey Buddy" or "Hey Freefall" wakes it once; it then listens until "stop" or "quit".
- Questions are answered by voice.
- Opening, closing, minimizing, maximizing and placing windows, sound, brightness,
  alarms and timers run at once, without a model.
- Presentations: a spoken request becomes an editable PowerPoint file.
- It works with an API key (Anthropic, OpenAI, Google, OpenRouter), a ChatGPT plan
  through the Codex CLI, or a local model, like Freefall. No key is stored in this project.

## Build (macOS, Apple silicon)

The scripts expect this layout:

    pcbuddy/
      build.sh  quick.sh   (copies of the two files in this folder)
      src/                 (this repository)
      vendor/              (pip install --target vendor python-pptx lxml XlsxWriter)
      Buddy.app            (a copy of the released Freefall.app, used as the base)

Then run `./quick.sh build.log`.
