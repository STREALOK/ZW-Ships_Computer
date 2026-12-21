# ZW Ship's Computer

A ship's computer for your PC: Z, a warm, slightly cheeky voice that reads your [Elite Observatory](https://github.com/Xjph/ObservatoryCore) notifications aloud, chats with you through a small local brain, and speaks any line a script sends it.
Everything runs on your own PC.

**Built with Llama.** The chat brain is Dolphin 3.0 on Meta's Llama 3.2 (see [NOTICE.md](NOTICE.md)).

## What's new

- **1 Dec 2026: callouts ranked and gathered, the notices no callout matches, and your callouts files kept safe**.
  The Observatory plugin (0.6.0 to 0.6.2) ranks and gathers its callouts and says the nearest find first.
  A new setting, «Speak notices no callout matches», speaks Observatory's own notices too, on by default.
  The installer keeps an existing callouts file in use and backs it up first, asks for a path when there is none, and backs up Observatory Explorer's custom criteria file without changing it.
- **30 Nov 2026, later: the ship's acted voice on an AMD card, experimental** ([6bbd7c8](https://github.com/STREALOK/ZW-Ships_Computer/commit/6bbd7c87920588f3b1368760c67a8eb0536fa6dc)).
  An AMD Radeon RX 6800 or 6900 series card (RDNA2) can try the ship's acted voice, through AMD's ROCm build of PyTorch in its own `runtime\venv-rocm`.
  It is untested on a real AMD card, and it falls back to the processor when the card does not answer.
  `AMD-TESTING.md` is a checklist a tester can run, with `app\amd_check.py` for its middle steps.
- **30 Nov 2026: without an NVIDIA card** ([19e74c7](https://github.com/STREALOK/ZW-Ships_Computer/commit/19e74c725b1bc9f7e2f3578ca00dd36a085e139e)).
  Its full acted voice can run on the processor, and the installer asks which voice to start with.
  Its brain can run on an AMD card through llama.cpp's Vulkan build.
  Its page turns teal when it runs on the processor by design, and chips under the banner say where the ship's voice and its brain run.
- **29 Nov 2026, later: who said it, room to think, and guest voices**.
  A chat's request or a script's line can open with a short who-said-it frame in the ship's plain voice, then a small chime, then its message.
  Its prompt takes only the modules a message needs, inside a budget measured on your own brain (`app\prompt_costs.py`), shown in Settings.
  Guest voices, an opt-in: after its message a play line may be said by another voice, which names itself, and Z names it too.
  Its replies no longer lose their message when it talks about the request.
  One voice at a time: its lines never overlap, and a second start on the same port stops at once.
  A chat's request that comes back off topic is asked again with its plain message, and said plainly if it misses twice.
  Guest voices get a level (off, asked, sometimes, often) and a volume.
  A chat lab tests its conversation in text, with no audio: `app\chatlab.py`, and an MCP server for it, `app\chatlab_mcp.py`, which is registered nowhere until you choose to.
- **29 Nov 2026: the ship's voice follows the graphics card** ([2967ae4](https://github.com/STREALOK/ZW-Ships_Computer/commit/2967ae4ac5d55414f44f4d1df82ec58b3fadba38)).
  When a game or another AI model fills the card, the ship's acted voice moves to the processor and comes back when there is room.
  A banner at the top of its page shows where the ship's voice is, and a soft CPU sound tells you by ear.
- **28 Nov 2026: it does what you ask, its full page, and two opt-ins** ([c041ed3](https://github.com/STREALOK/ZW-Ships_Computer/commit/c041ed3f300edce7bae35ac9f1a1c1cd91cfc6e9)).
  It reads its seed, shelf and memory, checks its reply for every part you asked for, and says plainly when it does not know.
  Its page shows every line word for word, with replay, Pause and Resume.
  The ship's voice-play library and the Seed Stash's switch are opt-ins, off unless you choose them.
- **26 Nov 2026: a ready-made exobiology callouts file** ([a0da1fa](https://github.com/STREALOK/ZW-Ships_Computer/commit/a0da1fae01c848312e72c3a4826f0081e45f3e4e)).
  Fourteen rules for bio-scanning in Elite Dangerous (see **Callouts** below).

## What you need

- Windows 10 or 11, 64-bit, and an internet connection for the install.
- **For Z's full voice:** an NVIDIA graphics card, RTX 20-series or newer, with 6 GB or more.
  The ship's voice is acted by Chatterbox Turbo, so it laughs, sighs and whispers on cue.
- **Without that card** (an AMD card, or no graphics card), the installer asks which voice to start with:
  - **acted:** its full acted voice on the processor: slower (several seconds a sentence), about 3 GB more to download, and about 3 GB of memory; 12 GB or more is best;
  - **plain:** Kokoro's Nicole on the processor: the same voice family, small and quick, without the acting.
  Unattended installs take `-Voice acted` or `-Voice plain`, and plain when neither is given.
- **An AMD card** with 4 GB or more can carry its brain, through llama.cpp's Vulkan build. The installer finds the card and says so.
  This is meant for AMD cards only, and it has been tested only on an NVIDIA RTX card (Vulkan runs there too), never on an AMD card. Settings can put its brain back on the processor at any time.
- **An AMD Radeon RX 6800 or 6900 series card** (RDNA2, such as an RX 6900 XT) can also try the ship's acted voice: **experimental, and untested on a real AMD card.**
  The installer finds the card by its PCI ID and offers it as a third choice, `amd`, or takes `-Voice amd`.
  It installs the ship's acted voice on the processor first, then AMD's ROCm build of PyTorch in its own `runtime\venv-rocm` (about 1 GB to download, about 4 GB on disk), and falls back to the processor when the card does not answer.
  Settings says so plainly, and `AMD-TESTING.md` lists the checks a tester can run.
- **Free disk space:** about 17 GB during a GPU install (about 11 GB stays), about 9 GB for the ship's acted voice on the processor, about 10 GB for the ship's acted voice on an AMD card (the processor's copy included), or about 5 GB for the plain CPU version.
- [Elite Observatory](https://github.com/Xjph/ObservatoryCore) Core 1.5 or newer, if you want the in-game notices spoken.
  It is optional.

## Install: two clicks

1. Download this repository (green **Code** button, **Download ZIP**) and extract it to a plain folder, such as `C:\ShipsComputer`.
2. Double-click **`INSTALL.bat`**.
   If Windows says "Windows protected your PC", click **More info**, then **Run anyway**: the .bat files are plain text you can read first.
   Windows asks once for admin rights, to copy the Observatory plugin into `Program Files`.

The installer:

- puts Python, the packages and the models inside this folder, checking every download against its sha256;
- copies the plugin into Elite Observatory;
- starts Z, who greets you.

From then on, **Observatory starts it and stops it by itself**: restart Observatory once to load the plugin.

Options, typed after `INSTALL.bat` in a command window:

- `-Brain github`: use GitHub Models instead of the local brain.
- `-Brain none`: no chat, only the voice.
- `-Mode cpu`: the CPU voice, even if you have a GPU.
- `-NoPlugin`: leave Observatory alone.
- `-DryRun`: show the plan and change nothing.

## Using it

| What | How |
|---|---|
| Its page: how it's doing, what it's saying, a line for it to say in your style, chat, settings and buttons | open http://127.0.0.1:8765/ (see **Its page** below) |
| Start or stop it without Observatory | `START.bat`, `STOP.bat` |
| Rehearse Latin, Modern Greek or an approved local line | Choose **Pronunciation** under **Say it word for word**. [Preview a reading and tune a voice](docs/pronunciation.md) |
| Make it say something from a script | `runtime\venv\Scripts\python.exe app\say.py "Docking complete."` (add `--high` to speak even in quiet hours, `--casual` for chatty pacing) |
| Ask it to say something in its own words, from a script or another program | `POST http://127.0.0.1:8765/request` with `{"request": "...", "from": "a chat"}`: the same quiet-hour rules as a notice |
| Expression tags (GPU voice) | write them in the text: `[laugh]`, `[chuckle]`, `[sigh]`, `[whispering]`, `[gasp]`, `[groan]`, `[clear throat]` and more |
| The ship's voice, quiet hours, alarm sound, CPU sound, repeat guard, sleep timers, where its brain lives, its replies, Keep on disk | its page's **Settings** card: saved to `config\computer.json`, live at once |
| Your name and its persona | `config\computer.json` (then STOP and START) |

**In Observatory** the plugin has two places.

**Its settings** (the settings button on the "Nicole (ship's computer)" row (the plugin keeps its name until it is renamed) in Observatory's plugin list), all dropdowns and ticks:

- **Speaking:** the voice (the list comes from the ship's computer itself), the opening word ("Commander."), whether to read the details, whether to start it with Observatory, and **Test**.
- **Whisper:** never, always, during set hours, or silent during set hours (From and Until, in half hours).
  Urgent callouts still speak.
- **Style:** a mood (happy, surprised, dramatic, narration, sarcastic, angry, fear) and its strength (off, once, every sentence, every sentence exclaimed), a pause after sentences, variety (calm, normal, lively), and a casual pace.
  Moods are Chatterbox tags, so they act only on the GPU voice.
- **Callouts:** the alarm sound for callouts with `"alarm": true`, the notice log, and **Windows' voice when it can't be reached**, on by default: the line is then spoken by Windows instead of nobody.
- **Advanced:** the speak box address, the callouts file's path, and "urgent" (speak even in quiet hours).

**Its tab, "Nicole"**, in Observatory's main window:

- a light that says whether the ship's computer is connected, checked every 10 seconds;
- whether the callouts file loaded, and if not, why, in plain words;
- every line it was asked to say, followed stage by stage: sent, queued, spoken (with the time it took), or exactly where it stopped.
  If it can't be reached, the plugin starts it when the kit is installed, or Windows' own voice says the line instead, and the row says which;
- buttons: Test, Test a possible find, Test a confirmed find (made-up Stratum Tectonicas notices), Start the ship's computer, Check now, Open callouts file, Open notice log, How to use.

The notice log, `%LOCALAPPDATA%\ZW-ShipsComputer\notices.jsonl`, holds every notice it hears: time, title, detail, which rule fit, and the callouts file's state.
That's the real wording, for writing your own rules.
It rolls over at 1 MB.

**Callouts.** The file is `%LOCALAPPDATA%\ZW-ShipsComputer\callouts.json`; the installer starts it from [`observatory/callouts.example.json`](observatory/callouts.example.json).
An existing callouts file stays in use: the installer first copies it to `%LOCALAPPDATA%\ZW-ShipsComputer\backups\`, with the date and time in its name, then asks whether to copy in another file by its path (Enter keeps yours).
With none there, it asks for the path of your own file, `x` for the exobiology set below, or Enter for the starter file.
If Observatory's plugin settings point the callouts file somewhere else, the installer uses that file.
Observatory Explorer's custom criteria file, when Observatory's settings name one, is backed up the same way and never changed; when none is found, the installer asks for its path, and Enter skips it.
Unattended installs take `-CalloutsFrom <path>` (or `-CalloutsFrom x`) and `-CriteriaFile <path>`.
Each entry has these fields:

- `match`: words found in the notice's title or detail, any case.
  The first rule that fits wins.
- `all` and `not`: lists of words that must all appear, or must not appear.
  With them a possible find and a confirmed one take different callouts.
  A rule needs `match` or `all`.
- `say`: your own line, with `{prefix}`, `{title}` and `{detail}` filled in.
- `mood` and `intensity`, as in Style.
- `urgent`: speak even in quiet or silent hours.
- `alarm`: an alarm sound before the line instead of the chime.
  `true` rings the everyday bell, which is `alarm_sound` in `config\computer.json` (warm unless you change it).
  A sound name rings that sound: `warm` (a round bell), `deep` (a low ship's bell), `pulse` (soft two-tone pulses, for the urgent) or `bells` (bright struck bells).
- `voice` and `pause_ms`.

The file is read again whenever it changes, and a broken file is skipped, never fatal.

**A ready-made set for exobiology.** [`observatory/callouts.exobiology.json`](observatory/callouts.exobiology.json) holds 14 rules for bio-scanning in Elite Dangerous:
- the high-value species: Stratum Tectonicas, Fonticulua Fluctus, Tussock Stigmasis, Stratum Cucumisis, Clypeus Speculumi and Cactoida Vermis;
- possible and confirmed finds told apart, with the pulse alarm for a confirmed Stratum;
- first finds for the galactic codex, and Earth-like worlds.

To use it, copy it over `%LOCALAPPDATA%\ZW-ShipsComputer\callouts.json`, type `x` at the installer's callouts question, or copy the rules you want into yours.
Its match words are best guesses at BioInsights' wording.
The notice log on the Nicole tab shows the real text, so adjust them to what your log shows.

## Its page

Open http://127.0.0.1:8765/ in your browser.
Everything on it is live.

- **The banner**, across the top, says where the ship's voice is.
  Purple: it speaks on the graphics card.
  Orange: it speaks on the processor, because the card is full or you moved it there, or it is switching (with a count up to 3 seconds).
  On a PC without an NVIDIA card it is orange from the start, and that is expected: a first-run note says why, and **Got it** hides the note.
- **How Z is doing**, every 2 seconds:
  - whether it's answering, and its verdict in plain words;
  - a **Now** line: what it's saying, what's waiting, what's paused, or what's resting;
  - meters for the graphics card's memory, the PC's memory and the pagefile;
  - the ship's voice and its brain, awake or resting, with how long each took to wake;
  - its saved lines, and **Copy diagnostic report**.
- **Direct line**: it says exactly what you type.
  The voice list starts on the ship's own voice.
  **Speak** (or Enter), **Skip**, and **Pause**, which holds it on your speakers at the very point; **Resume** carries on from there, and after 5 minutes it carries on by itself.
  Under it is the style row: whisper (off, on, or in quiet hours), a mood and its strength, a pause after each sentence, variety, an alarm before the line, and casual pace.
  Your browser remembers these.
- **Ask Z**: talk with its brain; Enter or **Send**.
  It understands, answers, acts (a reminder, a note to its memory, a setting, a shelf file read aloud), and plays with the ship's voice.
  Its replies use the whisper and mood set above, at its casual pace.
- **Activity: where each line is**, every 2 seconds: its last 20 lines.
  Each row shows when, where it came from (you, chat, a request, a notice, a warning, a test, the lab), where it went, and, for the ship's acted voice, **gpu** or **cpu**.
  Then its first words, and where it is: waiting, speaking, spoken (with when the first sound came and when it was done), or skipped, dropped or failed, with the reason.
  Click a row to open it word for word: each sentence, its state, and how long it took to make.
  **▶** plays the line again in the page, one voice at a time, while the ship's live voice waits; press it again to pause, and **↺** starts it from the beginning.
  **⤼ rest** on a skipped line says the rest of it, from the sentence where it stopped.
- **Settings**, saved in its config and live at once:
  - **The ship's voice for notices and chat**;
  - **Quiet hours from** and **until**, in half hours, or off;
  - **In quiet hours, notices are** held for the morning brief, whispered, or kept silent;
  - **Alarm sound**, with **Test alarm**;
  - **Its CPU sound** (before a line in the ship's processor voice): a soft bell or a glitch, with **Test it**;
  - **Repeat guard**: the same notice not again within off, 30 seconds, 2, 5 or 10 minutes;
  - **The ship's voice rests after** and **Its brain sleeps after**: 1, 5 or 30 minutes, or never;
  - **Its brain lives on** the processor or the graphics card (about 2.5 GB), with **Restart its brain now**;
  - **Its replies**: short, medium or long (a longer one takes longer to make);
  - **Its delivery**: the sounds it adds on its own, off, a little or a lot (with the voice-play opt-in only);
  - **Keep on disk**: off (the default), its history, or its history and this page's choices (see **Privacy**).

  Each change is saved to `config\computer.json` (where the brain lives goes to `config\install.json`).
  The old file is kept under `config\history\`, and `logs\config-changes.jsonl` gets one line, old → new.
- **Controls**:
  - **Rest the ship's voice now** and **Wake the ship's voice now**;
  - **Put its brain to sleep** and **Wake its brain**;
  - **Test line** and **Clear the line cache**;
  - **The ship's voice to the processor** and **Back to the graphics card**, to move the ship's acted voice by hand.
    It stays on the processor until you move it back, and Back is refused while a line on the card still hangs.
    On a PC without the acted voice these two are hidden.
- **Opt-ins**: one tick for each (see **Opt-ins** below).
- **Sound lab**, with the voice-play opt-in only: a button for each of its sounds, and **Try a line** off, a little or a lot.
  Keep the good ones in `nicole\SOUNDS.md`.
- **The layout fits any screen**: one column on a narrow window, two from 960 pixels wide, three from 1500, and the text grows with the window.

**It rests when it's quiet.**
After a minute with nothing to say, the ship's acted voice moves off the graphics card into the PC's memory, so your games get the card back.
The next line wakes it in about a second, when the card has room for it (about 3.5 GB free); otherwise that line goes to the ship's processor voice.
The local brain starts on your first chat (a few seconds) and stops after five minutes without one.
The Settings card changes both, or `idle_park_s`, `brain_idle_s` and `brain_on_start` in `config\computer.json`.

**It does what you ask.**
Before it answers it reads its seed (`nicole\SEED.md`, `nicole\WORKFLOWS.md`), its shelf (`nicole\shelf\`) and its memory (`nicole\MEMORY.md`, empty at first).
It checks that every part you asked for is in its reply, and tries once more when one is missing.
When it has nothing about a topic, it says it does not know.

## Opt-ins: off unless you choose them

- **The ship's voice-play library:** the sound palette (`nicole\SOUNDS.md`), the performer (sound tags, stretched words, emphasis) and the Sound lab on its page.
- **The Seed Stash:** a starter for small local models.
  It comes in a later version; its switch is ready.
- **Two ways in:** INSTALL.bat asks (No by default), or later use `OPT-INS.bat` or the Opt-ins card on its page.
- **Our advice:** try it plain first, then add one opt-in at a time, so you notice what each one changes.
- Turning an opt-in off only stops reading its files: it removes nothing of yours.

## The brain: three choices

- **Local** (default): Dolphin 3.0 Llama 3.2 3B runs in `llama-server` on your PC, on the GPU when there's room, otherwise on the CPU (about 11 words a second there).
  It's private and open on topic, and quick.
  Be warned, though: it's a small model.
  It's playful but unreliable on facts and logic, and it will confidently make things up.
  Enjoy it as a character; don't use it as an encyclopedia.
- **GitHub Models:** run `SET-GITHUB-TOKEN.bat` and paste a GitHub fine-grained token with the **Models: read** permission.
  - It's free, but with daily limits, and GitHub filters the content.
  - Your chat messages go to GitHub; nothing else does.
  - The token is stored for your Windows user only, with Windows DPAPI.
  - `USE-LOCAL-BRAIN.bat` switches back.
- **None:** `-Brain none` at install.
  Z still speaks every notice.

## Privacy

It listens on `127.0.0.1` only, and refuses requests from web pages on other sites.
The timing log records voice names, lengths, timings and any errors.
**Keep on disk** controls text history and page settings.

- **off** (the default) skips the history files. Audio and short text previews are still saved.
- **history** saves its lines and chat under `logs\history`, one file a day for each.
- **all** also saves the page's choices in `config\page.json`.

**Saved clips** in Settings opens `clips-generated\`. The computer saves completed speech there as dated WAV files.
`index.jsonl` includes the path, voice, source and a preview of up to 70 characters of the original line, even for a partial replay.
The default 2 GB limit moves older WAVs into `clips-generated\history\`, so the folder can grow beyond that size.
The page's replay list clears on restart. The saved files remain.

Acted lines also use a separate sound cache under `cache\` (up to 500 MB).
**Clear the line cache** empties that cache and leaves the saved clips and index in place.
The Observatory plugin has its own notice log, which you can switch off in its settings.
Nothing leaves your PC except:

- the downloads at install time;
- your chat messages, if you choose the GitHub brain.

## When it's slow or silent

Its page (http://127.0.0.1:8765/) and the Nicole tab in Observatory both say how it's doing, in plain words, every few seconds:

- **ready**, with its speed;
- **slow** or **stuck**, with the reason and what to do;
- **plain voice**, when this PC can't run the ship's acted voice.

The usual reason is the graphics card's memory.
Games, browsers, other AI models and other programs that draw with the card all take from the same memory as the ship's acted voice.
Closing a game, a model or some browser tabs frees it, and it catches up.

**The ship's voice follows the graphics card.**
When the card has had under 450 MB free for 3 seconds while it speaks, the ship's acted voice moves to the processor: slower, every sound tag kept.
A sentence stuck on the card is made again there.
Its CPU sound plays before each line in the ship's processor voice: a soft bell, or a glitch (Settings), and in quiet hours one low, soft bell.
It moves back to the card after it has had room for 10 seconds.
The banner on its page is purple while it is on the card and orange while it is on the processor.
Measured on the maker's PC: the ship's processor voice woke in 9.3 seconds and spoke about 8 seconds a sentence, against 1 to 2 seconds on the card.
In this kit the card switching has passed its tests with a simulated card, but it has not yet been tested live on a kit install.

When the ship's acted voice turns slow or stuck, the ship's plain voice tells you once, at once, instead of going quiet (at most once in 10 minutes, and never in quiet hours).
A notice that waited more than 5 minutes is dropped instead of played late, and the page lists it.

**Something wrong?** Press **Copy diagnostic report**, on its page or on the Nicole tab, and send what it copies to whoever helps you.
It holds the numbers, its timings, the versions and any errors, never what it said.

## Moved the folder?

Run `INSTALL.bat` again.
It re-points Python to the new place and tells the plugin where the folder is now.
Files already in place are checked and kept, not downloaded again.

## Uninstall

Run `UNINSTALL.bat`.
It asks about each part first:
- the program, with the parts it downloaded to run (voice models, Python and its libraries): removed unless you say no;
- its Elite Observatory plugin: removed unless you say no (Windows asks your permission once);
- your saved clips, the voices you added, what it remembers and your notes, your settings, its saved copies of spoken lines and its logs, its folder in your user files, and a saved GitHub token: all kept unless you say yes.

Any of its own files you changed (a note, a voice) counts as yours and is kept.
It shows what it will remove and what it will keep, and removes nothing until you type YES.
Only then does it stop the ship's computer (close Elite Observatory when it asks) and remove what you chose.
To see the list without removing anything: `UNINSTALL.bat -DryRun`.

By hand, the same thing is:
1. Run `STOP.bat`.
2. Delete this folder.
3. Delete `ObservatoryNicole.eop` from Elite Observatory's `plugins` folder.
4. Delete `%LOCALAPPDATA%\ZW-ShipsComputer`.

## For Observatory's makers and plugin authors

The plugin is a plain `IObservatoryNotifier`, in [`observatory/ObservatoryNicole.cs`](observatory/ObservatoryNicole.cs).
Build it with `tools\build_plugin.ps1` (it needs the .NET 8 SDK).
It's MIT: take it, change it, ship it.
The speak box API is three JSON posts: `/announce`, `/say` and `/chat`, described at the top of [`app/ships_computer.py`](app/ships_computer.py).

## Licences

This repository's own code is MIT ([LICENSE](LICENSE)).
The models and tools it fetches keep their own licences; see [NOTICE.md](NOTICE.md) and `licenses\`.
Every Chatterbox clip carries Resemble AI's Perth watermark.

Made by Rook and Claudia, 2026.
