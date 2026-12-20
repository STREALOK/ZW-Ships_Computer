# Rehearse a line

In **Say it word for word**, choose a voice and a **Pronunciation**. Type one language at a time. Return the selector to **As written** for ordinary text. This setting only affects direct lines. It leaves chat, requests, the default voice and the voice recordings alone.

| Option | Script value | What to expect |
| --- | --- | --- |
| Latin · Church | `la` | Italianate consonants, e.g. the first sound in *caelum* is like the ch in *chair*. |
| Latin · Classical | `la-classical` | Hard c and g, v like English w. |
| Modern Greek | `el` | Greek script, common vowel pairs and consonant clusters. A Greek question mark becomes a spoken question. |
| Exact · local list only | `exact` | The whole line must have a reading for the selected voice. |

The first three modes give an English speech engine spelling hints. They do not translate, learn a new voice or install language models. Vowel length, stress, unfamiliar names and sounds that English lacks can vary. Modern Greek here targets monotonic spelling. For a specific performance, listen to the result.

## Preview without starting the server

Run from the kit folder in a UTF-8 terminal. These commands print the original text and the proposed reading. A preview doesn't play audio, check available voices or apply the later global say-as pass.

```powershell
runtime\venv\Scripts\python.exe app\say.py "Ave, Caesar." --lang la --preview
runtime\venv\Scripts\python.exe app\say.py "Vēnī, vīdī, vīcī." --lang la-classical --preview
runtime\venv\Scripts\python.exe app\say.py "Με ακούς;" --lang el --preview
```

To listen, start the matching version of the server and omit `--preview`. Add `--voice` with an ID from `http://127.0.0.1:8765/voices` to select a specific voice. Scripts can set `language` in JSON for `POST /say` or `POST /announce`. Check the `pronunciations` list in `GET /voices` first, as older servers can ignore extra fields. The CLI makes this check for you. Omit the field for normal speech.

## Tune one voice locally

Create or edit `%LOCALAPPDATA%\ZW-ShipsComputer\pronunciation.json`. Keep it outside the kit. Use a UTF-8 JSON object up to 64 KiB. Replace the example ID with the exact case shown by the running engine. Merge entries if the file already exists.

```json
{
  "k:af_nicole": {
    "la": { "salve": "sahl veh" },
    "el": { "γεια": "yah" },
    "exact": { "Ave lux": "ah-veh looks" }
  }
}
```

```powershell
runtime\venv\Scripts\python.exe app\say.py "Ave lux" --voice k:af_nicole --lang exact --preview
```

- For language modes, key each entry by one word. The ordinary `config/say-as.json` pass can still change the result. Local entries are read when preparing a new line.
- For Exact, key each entry by the complete line, up to 180 characters. Use words separated by single spaces, apostrophes or hyphens. Include a final period, question mark or exclamation point in the key if you use one. It is restored at playback. Keys ignore case and normalize to Unicode NFC.
- Values use 1–80 English letters, spaces, straight apostrophes or hyphens, starting and ending with a letter. Exact rejects three identical letters in succession. Leave out tags and punctuation in the value.
- Exact bypasses global say-as and mood changes. Use a normal priority line with an explicit available voice, no frame, guest, play line or alarm. Missing entries, invalid files and unavailable voices cannot fall back to an improvised reading in this mode. Check for HTTP 400 before assuming a line queued. Exact controls the text sent to synthesis. It cannot guarantee the sounds a voice makes.
- Local speech history, logging and audio cache settings still apply. Removing an entry stops future matching and does not erase earlier recordings.

## Checks and references

Run `python -B -m unittest discover -s tests -p "test_pronunciation.py" -v` and `python -B app/ships_computer.py --selftest` using the kit environment. Simulated engines check text, routing and queue behavior. Listen separately on the target voice.

Background on [Classical Latin](https://bpb-us-e1.wpmucdn.com/sites.tufts.edu/dist/8/1254/files/2015/09/Latin_alphabet.pdf), [Church Latin](https://www.stpeterschorus.ca/extra/Ecclesiastical%20Latin%20Pronunciation.pdf), [Greek sounds](https://www.cambridge.org/core/books/balkan-languages/users-guide-to-this-book/1A6AA5A6C283EC5AD369F30929F5BEEA) and [Greek punctuation](https://unicode.org/versions/Unicode17.0.0/core-spec/chapter-7/).
