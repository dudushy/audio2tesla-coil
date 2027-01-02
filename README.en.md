# coil-prep

[🇧🇷 Português](README.md) · 🇬🇧 English

Web app (runs in Docker) that turns a song (YouTube or Spotify link, or file) into its **melody as a square wave**, ready to play on a **plasma speaker** (musical mini Tesla coil) connected by a 3.5 mm cable to a laptop.

The coil plays **one note at a time** as a low-fidelity square wave, so the app does not "clean" the mix: it extracts the **melody** only and renders it as a square wave inside the frequency range the coil plays well.

```
link or file → (excerpt start/end) → (Demucs: isolate a stem) → notes (GAME for the song's sung vocals, HSPE for recorded voice, Basic Pitch for instruments, or .mid) → 1 voice at a time
→ audio: rhythm snapped to the song's tempo grid → whole song shifted by octaves to the middle of the range
→ octave chosen by contour inside the coil range → 50% square wave (peak -8 dBFS) → WAV + MIDI
```

## Install from the prebuilt image (Portainer / Raspberry Pi)

No clone or build needed. Images exist for amd64 and arm64 (on a Raspberry Pi, `uname -m` must print `aarch64`):

| Tag | Contents |
|---|---|
| `ghcr.io/dudushy/audio2tesla-coil:lite` | No PyTorch: `.mid`, `.nbs`, recording and full-mix (`mix`) transcription. Recommended for Raspberry Pi. |
| `ghcr.io/dudushy/audio2tesla-coil:latest` | Full, with stem separation (Demucs, RoFormer) and YourMT3+. Needs much more memory, disk and CPU. |

**Portainer:** **Stacks → Add stack**, name it `audio2tesla-coil`, choose **Web editor**, paste [`docker-compose.portainer.yml`](docker-compose.portainer.yml), add the variables below under **Environment variables**, then **Deploy the stack**.

| Variable | Default | Purpose |
|---|---|---|
| `COIL_LAN_IP` | empty | The host's LAN IP (e.g. `192.168.0.50`), added to the HTTPS certificate. Recommended. |
| `COIL_TAG` | `lite` | `latest` for the full version. |
| `COIL_PORT_HOST` | `1337` | Host port, if 1337 is taken. |
| `COIL_HTTPS` | `1` | `0` disables HTTPS (no microphone when opened by IP). |

**Plain Docker:** download `docker-compose.portainer.yml` and run `COIL_LAN_IP=<IP> docker compose -f docker-compose.portainer.yml up -d`.

Open `https://<IP>:1337` and accept the self-signed certificate warning.

- On `lite`, **Automático** does not separate the vocals and transcribes the whole mix; **Só a voz** (vocals only) and the `other` and `vocals` parts need the full version.
- Data lives in the `coil-data` volume. For YouTube cookies: `docker cp cookies.txt <container>:/data/cookies.txt`.
- **Update:** in Portainer, **Editor → Update the stack** with **Re-pull image**; in a terminal, `docker compose -f docker-compose.portainer.yml pull`, then `up -d`.
- The API has no authentication: trusted networks only.

**Publishing a release (maintainer):** change `version` in `pyproject.toml` (and `__version__` in `src/coil_prep/__init__.py`, which a test checks) and merge to main: the Docker workflow publishes `X.Y.Z`, `X.Y.Z-lite`, `latest` and `lite` and creates the `vX.Y.Z` tag itself. Or **Actions → Docker → Run workflow** to refresh only `latest` and `lite` (picks up the newest yt-dlp). After the first publish, set the package visibility to **Public** under **Packages → audio2tesla-coil → Package settings**.

## Usage (building from source)

Requires [Docker](https://docs.docker.com/engine/install/) with Compose.

```bash
git clone https://github.com/dudushy/audio2tesla-coil && cd audio2tesla-coil
docker compose up --build
```

Or run `./start.sh` (Linux, macOS, WSL): it starts the app in the background and **prints the address to copy** to other devices on the network. `./start.sh --ip` only prints the addresses.

Open **http://localhost:1337** (or `http://<laptop-IP>:1337` from another device on the LAN) in the browser of the laptop connected to the coil, paste a link or upload a file (audio, `.mid` or `.nbs`, up to 100 MB), choose who carries the melody (see below), hit **Gerar** (generate), listen to the result and the original, and download the WAV. Audio plays **in the browser**, so it comes out of the laptop's headphone jack, the same one wired to the coil. **Start with the volume LOW.**

- The interface is in Portuguese. **Who carries the melody:** **Automático** (default) separates the vocals with Demucs; if the song is sung it follows the voice and fills pauses of 1 s or more with the instruments, otherwise it transcribes the instruments. **Só a voz** uses vocals only and **Instrumentos** uses instruments only. Single methods and parts are under **Opções avançadas**.
- **Editing:** each result opens in a piano roll. **Lista de notas** edits pitch, start and length through form fields, without dragging, and works with a screen reader.
- Dark theme by default, with a light one behind the ☀/☾ button. Everything works from the keyboard, and on phones the navigation sits at the bottom of the screen.
- The home page can also **record from the microphone** (humming or music playing). Browsers only allow it on `https` or `localhost`, so port 1337 serves both HTTP and HTTPS: pages opened by LAN IP are redirected to `https://` (self-signed certificate in `data/tls/`; accept the browser warning once per device). `COIL_HTTPS=0` disables it.
- First run downloads the Demucs weights; separation runs on **CPU** (a few minutes per song) and is cached.
- Data lives in `./data` (git-ignored); model weights live in a Docker volume.
- Without calibration the app uses 100-800 Hz. The **Calibrar** page plays each note from C1 to B8 for 2 s (with a 3 s rest between notes) and asks whether you heard it on the coil (volume LOW); generated melodies are then folded by octaves onto the heard notes. Stored in `data/device.json`.
- **Conversion methods** can be combined (each one becomes a result): note transcription, exact pitch (solo voice/instrument, with [HSPE](https://github.com/IAHispano/HSPE)), Minecraft **note block style** (one strike per 0.1 s tick, 25 notes, FFT pitch), **melody + bass** ("1-bit" style: one voice that plays the melody and drops short bass hits into its rests and long notes; see `src/coil_prep/arrange.py`), plus a **smart** option that generates 6 versions with different methods, gives all of them the same 0–10 grade against one reference (the separated vocals if the song is sung, otherwise the mix; see `src/coil_prep/grade.py`) and highlights the highest one. On 28 test clips with ground truth, picking the highest grade kept the coil on the right note 62% of the time, against 48% for always using the automatic method and, for `.mid`/`.nbs`, all tracks mixed. Minecraft `.nbs` files (Open Note Block Studio) can be imported (or searched and generated in one tap from the ~550-song [MC Utils](https://mcutils.com/note-block-songs) library), and every result or Soundpad take can be exported as `.nbs`.
- Stronger separation and transcription (combinable): Demucs, Demucs fine-tuned and Mel-Band RoFormer (vocals) separators; piano and guitar parts (htdemucs_6s); RMVPE vocal-pitch method; YourMT3+ multi-instrument transcription. Models download once into the cache volume, with resume.
- The **Partituras** page has a single search across 21 sources at once (one-voice melodies of Billboard hits from BiMMuDa, vocal melodies of ~190 rock classics from the Rock Corpus, ~95 Arduino buzzer songs, ~8.6k Bard Music Player MIDIs, ~1.4k OpenScore Lieder scores, links to score sites such as MuseScore, Flat.io and IMSLP, Lakh MIDI, MIDIWorld, XIVMIDI, MIDIsite, MC Utils and Note Block World `.nbs`, Mutopia, BitMidi, Free MIDI Chords, ~11k RTTTL ringtones from PICAXE and FlipperMusicRTTTL, ~350 MIDIs arranged for Tesla coils and floppy drives, Midis101, Chorus Encore, BeatSaver and other MIDI sites), showing where each result comes from; downloadable ones generate in one tap, the others open the site.
- The **Partituras** page also has a no-search **Library** (shelves with the most downloaded songs of Midis101, XIVMIDI solo arrangements, Tesla-coil MIDIs, famous classical pieces, Beat Saber highlights and BitMidi links, refreshed every 6 h) and a server-side **History** of everything generated (archives, links, uploads and recordings) to generate again without downloading.
- **Rhythm-game libraries:** BeatSaver (Beat Saber) maps have no pitches, only hand-placed hits synced to the bundled audio; the app transcribes that audio and cuts the notes at the map's blocks (the **Beat Saber rhythm** method, part of the smart mode for `other` and the mix, where it beat the pulse grid on `other` in 3 of 3 test maps and on the mix in 2 of 3; on sung vocals it did worse, so it is not used there). Chorus Encore (Clone Hero / Rock Band) charts carry the sung melody as real MIDI notes (`PART VOCALS`) and sometimes Pro Keys: the app reads only the chart's `notes.mid` with HTTP range requests and keeps those tracks. UltraStar karaoke `.txt` files (USDB requires an account) can be uploaded and become `.mid`. See `src/coil_prep/beatsaver.py`, `beatgrid.py`, `encore.py` and `ultrastar.py`.
- **Scores and text melodies:** besides `.mid` and `.nbs`, uploads accept MusicXML (`.musicxml`, `.xml`, compressed `.mxl`), ABC notation (`.abc`), RTTTL ringtones (`.rtttl`), buzzer code (Arduino `.ino` note arrays, Linux `beep` commands, `M300` G-code), karaoke `.kar` and `.txt` (UltraStar, RTTTL, ABC or buzzer code, detected by content); each becomes a `.mid` on arrival. RTTTL, ABC or buzzer text can also be pasted in the **Send** tab. PDF or photo scores are not read yet: export MusicXML or MIDI from a score editor. Command line: `python -m coil_prep.importers score.mxl out.mid`. See `src/coil_prep/importers.py`, `musicxml.py`, `abcnotation.py` and `notation.py`.
- The **Partituras** page builds melodies straight from note files; files from sites that forbid automatic downloads (BitMidi, FreeMIDI, NinSheetMusic, VGMusic, Note Block World) can be sent in the **Send** tab (personal use only).
- **Progress and remaining time:** while generating, each result shows the current stage, a progress bar, the elapsed time and an estimate of the time left; batches also get an overall bar that accounts for the queue and for stems already separated (cached). Download and Demucs report their own progress; the other stages use this machine's speed, learned on every run and stored in `data/timings.json` (delete it to reset). The first estimate on a new machine is a bit high and settles from the second run on. See `src/coil_prep/progress.py`.
- Rate each result (👍/👎 + reason) after trying it on the coil, or mark **Esta soou melhor** (this one sounded best) in a batch. Ratings go to `data/feedback.jsonl` with the conversion method and the result's measures, and a small model (logistic regression in NumPy, a few KB, rebuilt from that file in milliseconds) learns from them: with 10+ ratings it marks the **recommended** variation, and **Automático** switches to a method once it has 5+ ratings and a clearly higher chance of 👍. It does not retrain the separation or transcription models. See `src/coil_prep/learn.py`.
- Each generation runs in its own process (`src/coil_prep/worker.py`) and gives its memory back when it ends: the idle server stays at ~70 MB. `COIL_ISOLATE=0` generates inside the server instead.
- Port **1337** is published on `0.0.0.0` (LAN). The API has no authentication and downloads videos on request: trusted networks only; use `COIL_BIND=127.0.0.1` for local-only. On Windows with WSL in `mirrored` networking mode, the WSL firewall blocks other devices: run `./start.sh --liberar-firewall` once (asks for Windows administrator rights; opens TCP 1337 only; undo with `Remove-NetFirewallHyperVRule -Name 'audio2tesla-coil-1337'`). The new **Soundpad** page (`/soundpad`) is a full-screen grid of all notes (one pad per note, one colour per octave) with multi-touch chords, record/playback, WAV/MP3/MIDI/NBS export, a piano layout, a minimum tap length (so short taps survive Bluetooth) and a full-screen mode. With **Só as notas calibradas** (calibrated notes only) checked only the calibrated notes are shown.
- **Spotify track links** are accepted, but Spotify audio is DRM-protected and never downloaded: the app reads only the title, artist and duration from the public track page (no account or API key), finds the same recording on YouTube (within 20 s, no live/cover/remix versions unless the title says so) and uses that video. Albums, playlists, podcasts and `spotify.link` short links are not supported. See `src/coil_prep/spotify.py`.
- Download only content you have the right to use; YouTube's terms restrict downloads outside official means. Never commit audio.

⚠️ High voltage and plasma arc: follow the manufacturer's instructions and keep the volume low.

## Development

The server is Python (FastAPI, in `src/coil_prep/`) and the frontend is Angular with the [`@shyland-dev/ui`](https://www.npmjs.com/package/@shyland-dev/ui) design system (in `frontend/`). Docker builds both; outside Docker, build the frontend once before starting the server (otherwise pages answer 503 with the instructions).

```bash
# frontend: Node 26 (see frontend/.nvmrc)
cd frontend && npm ci
npm run build                   # writes to src/coil_prep/web/static/ (git-ignored)
npm run lint && npm test
cd ..

# server
uv venv --python 3.11 && source .venv/bin/activate
uv pip install -e ".[dev]"      # + ".[midi,separate]" for audio input and Demucs
ruff check . && pytest
python -m coil_prep.evaluate expected.mp3 generated.wav   # playability gate + note F1 vs an expected square-wave render
COIL_DATA=./data uvicorn coil_prep.web.app:create_default_app --factory --reload --port 1337
```

To work on the frontend, keep the server on port 1337, run `npm start` in `frontend/` and open `http://localhost:4200`: it reloads on every change and proxies `/api` to the server.

Third-party licenses (model weights are downloaded on first use, not baked into the image) are listed in the [Portuguese README](README.md#licenças-de-terceiros): the GAME (CC BY-NC-SA 4.0) and HSPE weights are non-commercial, the Mel-Band RoFormer and RMVPE weights are unverified, and YourMT3 via `mt3-infer` is ambiguous (GPL-3.0 upstream repo vs Apache-2.0 headers); build with `--build-arg WITH_MT3=0` to leave it out.

Credits: [Demucs](https://github.com/adefossez/demucs) (MIT), [Basic Pitch](https://github.com/spotify/basic-pitch) (Apache-2.0), [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense), [GAME](https://github.com/openvpi/GAME) (MIT code), [HSPE](https://github.com/IAHispano/HSPE) (MIT code), [SwiftF0](https://github.com/lars76/swift-f0) (MIT), [Angular](https://angular.dev) (MIT), [`@shyland-dev/ui`](https://www.npmjs.com/package/@shyland-dev/ui). License: [MIT](LICENSE).
