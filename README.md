<p align="center"><img src="assets/zabra-logo-256.png" alt="Zabra logo" width="128"></p>

# Zabra

Automatic movie & TV cleanup and AV1 encoding.

Zabra watches the folders you choose, renames scene releases to clean
`Title Year` / `Title Year S01E05` names, encodes them to AV1, and
keeps whichever file is smaller. One app, one queue, no manual work.

Status: early development (v0.x). Requires Windows 10 version 1809 or later
(64-bit) or Windows 11. Standalone installer below — everything
is bundled; running from source is also supported.

```
watch folders
  -> clean "Title Year" / "Title Year S01E05" names
  -> rename + move to the watch root, tidy the source folder
  -> AV1 encode (Zabra Standard preset)
  -> keep the smaller file (Recycle Bin for the other)
```

## Download & install

**[Download Zabra for Windows (latest installer)](https://github.com/KarmanPrime/Zabra/releases/latest)**

One file, everything included, nothing else to install.

1. Open the latest release and download `Zabra-Setup-<version>.exe` (about 50 MB).
2. Run it. Windows SmartScreen may warn (see below):
   **More info → Run anyway**.
3. Follow the setup wizard (watch folder, output folder, quality, schedule).
   It creates everything it needs and **launches Zabra when it finishes**.

No admin rights required. Installs per-user to `%LOCALAPPDATA%\Programs\Zabra`.

[Portable zip (no install)](https://github.com/KarmanPrime/Zabra/releases/latest) ·
[SHA-256 checksums (SHA256SUMS.txt)](https://github.com/KarmanPrime/Zabra/releases/latest) ·
[All releases](https://github.com/KarmanPrime/Zabra/releases)

### About the SmartScreen warning

The installer and exe are not code-signed yet, so Windows SmartScreen may show
"Windows protected your PC / Unknown publisher". Choose **More info → Run anyway**.
Verify the download against `SHA256SUMS.txt` first:

```
certutil -hashfile Zabra-Setup-<version>.exe SHA256
```

The source is public, and you can build the installer yourself with `build-product.ps1`.

## Safety guarantees

These are product promises, enforced in code and covered by tests:

1. **Safe removals.** Originals can be removed after a verified encode, to the
   Recycle Bin or a folder you choose; Settings also has "Remove the original"
   (off keeps both files). Files on network/removable drives, volumes with the
   Bin disabled, or files above the Bin's capacity are never recycled — they
   are kept and logged.
2. **Ebook/document folders are never touched** (`.epub .pdf .mobi .azw .azw3
   .kfx .djvu .cbz .cbr .fb2 .lit .doc .docx .rtf` anywhere in the tree).
3. **Unfinished files are never touched**: the configured Incomplete folder,
   files modified in the last 2 minutes, and files locked for writing are
   skipped until they are complete.
4. **Duplicates are never deleted.** Name clashes leave both files alone and
   log `CLASH` — no `(2)` renames.
5. **Only Zabra's own encoder process is ever stopped.** Other encoder
   processes are never killed.
6. **Interrupted encodes resume.** Shutdown, logoff, crash or Pause Now leaves
   the job queued; it does not count as a failure.

## Install (from source, for now)

Requires Windows 10 version 1809 or later (64-bit) or Windows 11.

1. Python 3.12+ and `py -3 -m pip install PySide6`.
2. Run `run.bat` (no console) or `py -3 zabra.py`.
3. The **first-run wizard** makes you choose your watch and output folders with
   Browse, then walks through quality, cleanup, active hours and autostart.

The built exe (`build.ps1`) already contains Python, PySide6 and the logo
assets; keep `presets\`, `tools\`, `config.json` and `icon.ico` next to it.

Installer and portable-zip builds are produced by `build-product.ps1`
(`dist_product\Zabra-Setup-<version>.exe`, per-user, no admin, encoder
bundled inside). You can also build it yourself from source.

## First-run wizard

Shown automatically when no config exists; re-runnable any time from
Settings → "Run setup wizard again". Pages: Welcome → Folders → Quality →
Encode options → Schedule. Quality has the Encoding speed slider; Encode
options has resolution, quality, speed, audio and subtitle choices, all
pre-selected with defaults so Next is enough.

## What it does

### Watching
- Scans the configured watch folders every 30 seconds (configurable).
- New encodes only start inside the active window (default 08:00–23:00).
  Scanning, renaming and cleanup continue outside that window.
- Skips Incomplete, ebook folders, sample clips, recently modified files and
  locked files; retries them on the next scan once they are complete.

### Naming
- Video extensions: `mkv mp4 avi mov wmv m4v ts webm flv mpg mpeg m2ts`.
- Output is `Title Year.ext` or `Title Year S01E05.ext`. `1x04` becomes
  `S01E04`; `S01E01E02` stays a double episode.
- Periods/underscores become spaces. Resolution, source, codec, audio, HDR,
  bracketed tags, site prefixes such as `www.UIndex.org -`, and `-GROUP`
  suffixes are stripped. `Part 1`, `Pt 2` and `CD1` become `Part N`.
- Original letter case is kept; a fully lowercase name is title-cased.
- The year is the last 19xx/20xx before the first junk token, so titles such
  as `Blade Runner 2049 2017` and `2001 A Space Odyssey 1968` survive.
- No title/year in the filename → the parent folder name is used; if neither
  works, the file is skipped and logged. Existing files are never renamed.

### Move and cleanup (before queueing)
1. Rename and move the video to the watch root, unless "Rename and tidy
   downloaded files" is off (then the file is left exactly where it is).
2. Clean name already used at the root, in the queue, or in the output folder
   → leave the file alone, log `CLASH`.
3. Locked files are skipped and retried next scan.
4. After the video moves, only known release leftovers (`.nfo .sfv .srr .md5
   .url .txt` and sample videos) are removed. If any other file remains —
   including subtitles, photos, documents or archives — the whole folder is
   left alone and the reason is logged. Junctions and symlinks are never
   followed.
5. The source folder and now-empty parents up to (not including) the watch
   root are removed with `rmdir`.

### Encode queue
- One encode at a time. The queue (`queue.json`) survives restarts. Drag rows
  to reorder; the new order saves immediately and never disturbs the running
  encode.
- Output: `<output_dir>\<clean name>.<ext>` where `<ext>` is `.mkv` (default)
  or `.mp4` when Output format is MP4. Written first as `.part` and renamed
  when finished.
- Encode settings come from the configured preset; the overrides are listed
  below. Zabra always uses its built-in encoder with the factory preset
  (`presets\zabra-standard.json` / `Zabra Standard`, SVT-AV1, same-as-source
  resolution, no upscaling). Old `preset_file` / `preset_name` keys are
  ignored. Set `"hb_json_progress": false` to force text progress parsing.
  The exact command line and tuning details are in
  [docs/development.md](docs/development.md).
- Per-file encoder output: `logs\handbrake\<clean name>.log` (newest 200 files
  or 30 days).

### Encoding speed (CPU usage)
The Settings card and the wizard's Quality page share a 4-stop slider. The
stored value is `cpu_usage` (`low`, `medium`, `high`, `max`; default `medium`).
Old configs without the key, or invalid values, load as `medium`. One mapping
in `hb_backend.cpu_profile()` turns the level into both the encoder option and
the subprocess priority; no CPU number is hardcoded in the factory preset.

| Level | SVT-AV1 `lp` | Windows priority | Effect |
|---|---|---|---|
| Low | ~25% of logical cores (min 1) | BELOW_NORMAL | PC stays responsive; slowest |
| Medium | ~50% of logical cores | BELOW_NORMAL | Balanced (factory default) |
| High | ~75% of logical cores | NORMAL | Faster; PC may slow a little |
| Max | all logical cores | NORMAL | Fastest; PC may feel slow |

Encoding speed scales with `os.cpu_count()` (rounded to the nearest core, at
least 1). Before each encode Zabra checks the source's colour characteristics
so SDR sources get a BT.709 tag while HDR sources pass through unchanged. A
failed check only logs a warning and never fails the encode. The exact `lp`
mapping and scan details are in [docs/development.md](docs/development.md).

A change applies to the next file only — a running encode is never restarted.
If an encode is in progress, Settings shows "Applies to the next file."
When an encode starts, the Activity line reads `Encoding at High CPU: <name>`
followed by a one-line summary such as
`1080p max · Balanced quality · Original audio · All subtitles`.

### Encode options
Every option has a config key, a default, and one backend mapping
(`hb_backend.encode_options_args`). Old configs without these keys, and
invalid values, load as the defaults. Unknown keys are ignored.

| Setting | Key / choices (default in bold) | CLI override |
|---|---|---|
| Max resolution | `max_resolution`: **source**, 2160, 1080, 720 | `--maxWidth` / `--maxHeight`; never upscales |
| Quality | `quality`: smaller (RF 34), **balanced (RF 30)**, higher (RF 26) | `--quality` (SVT-AV1 constant-rate-factor) |
| Encode speed vs. compression | `speed_preset`: faster (8), **balanced (6)**, smaller (4) | `--encoder-preset` |
| Audio | `audio_mode`: **original** (copy + AAC fallback) / stereo_aac | `--aencoder`, `--audio-copy-mask`, `--audio-fallback` / `--aencoder av_aac --mixdown stereo` |
| Audio bitrate | `audio_bitrate`: 128 / **160** / 192 / 256 | `--ab` (stereo_aac only) |
| Audio languages | `audio_languages`: **all** or ISO 639-2 codes (e.g. `["eng","por"]`) | Source scan selects matching tracks (`-a` indexes); first track only if none match |
| Subtitles | `subtitle_mode`: none, **all**, languages, forced_only | `--subtitle none` / `--all-subtitles` / explicit `-s` indexes / forced-track indexes or `--subtitle scan --subtitle-forced`; never burned in |
| Subtitle languages | `subtitle_languages`: list of ISO 639-2 codes | `-s` indexes from the source scan (languages mode only) |
| Output format (Advanced) | `container`: **mkv** / mp4 | `-f av_mkv` / `-f av_mp4`; MP4 restricts audio copy to aac/ac3/eac3/mp3 with AAC fallback and drops unsupported subtitle formats |
| Deinterlace (Advanced) | `deinterlace`: **auto** / off | `--decomb` / `--no-decomb --no-deinterlace` |

Chapters (`--markers`), metadata (`--keep-metadata`) and HDR dynamic metadata
(`--hdr-dynamic-metadata all`) are always enabled. SVT-AV1 preset numbers are
higher-is-faster (0–13); the built-in encoder accepts 4/6/8, and
lower RF means higher quality and larger files. There is no two-pass control:
SVT-AV1 constant-RF encodes ignore multi-pass, so `--no-multi-pass` is always
sent. Settings has an About / licences button with all bundled licence texts.

### Verification and size check
- Before an encode, free space must cover the source size + 2 GB on both the
  output and `.part` drives; otherwise the file waits without using an attempt.
- After the encode, the output is rescanned: it must have a video track and a
  duration within max(2 s, 1%) of the source. A failed check deletes the bad
  output, keeps the original and retries.
- Encode ≤ source → keep the encode and remove the source according to
  Settings (Recycle Bin or a chosen folder; or keep it if the checkbox is off).
- Source smaller → recycle the encode, move the source to
  `<output_dir>\<clean name>.<ext>` (clash → leave it, log).
- Both sizes logged in MB as `KEPT ENCODE` / `KEPT SOURCE`.
- The Activity bar shows an all-time saved total at its right end, persisted in `savings.json` (backfilled from `events.jsonl` on first run).

### Shutdown resilience and retries
- Interrupted encodes stay queued (shutdown, logoff, crash, Pause Now).
- First failure → `RETRY`; second separate failure → `FAILED`.
  "Retry failed" clears and rescans.
- Stale `*.mkv.part` / `*.encoding.mkv` in the output folder are recycled on
  startup only when no encoder process is running.
- Closing the window or Windows shutting down never shows a blocking prompt.

### Autostart and pause
- Autostart is a per-user Windows Startup-folder shortcut — no administrator
  rights, no Task Scheduler. Enable it in the wizard or Settings, or with
  `--install-autostart`; disable with `--remove-autostart` (recycles the
  shortcut).
- `Pause` creates `paused.flag` (survives restarts); `Pause now` also stops the
  current encode and requeues it. Scanning continues while paused.

### Logging
- `logs\pipeline.log` rotates at 5 MB × 5.
- `events.jsonl`: one JSON object per event (`RENAMED`, `MOVED`, `RECYCLED`,
  `CLASH`, `QUEUED`, `ENCODE_OK`, `ENCODE_FAILED`, `INTERRUPTED`, `RETRY`,
  `KEPT_ENCODE`, `KEPT_SOURCE`, `SKIPPED`, `MISSING`).

## Settings

| Setting | Meaning |
|---|---|
| Watch interval | Seconds between scans (default 30) |
| Active hours | Encode window (default 08:00–23:00) |
| Min video size (MB) | Default 0; samples excluded by name |
| Output folder | Wizard-chosen; factory default `%USERPROFILE%\Videos\Zabra` |
| Watch folders | Wizard-chosen; factory default `%USERPROFILE%\Downloads` |
| Incomplete folder | Never touched; factory default `<watch>\Incomplete` |
| Rename and tidy downloaded files | On by default; off leaves watch files untouched |
| Remove the original after a successful encode | On by default; off keeps both files |
| Send removed originals to | Recycle Bin (default) or a chosen folder |
| Encoder | Built in (AV1); no path setting |
| Encoding speed | Slider: Low / Medium / High / Max (`cpu_usage`, default Medium). Scales SVT-AV1 `lp` and process priority; applies to the next file |

Mouse wheel always scrolls the Settings/wizard page — it never changes a
slider, combo box, spin box or time edit. Click or use the keyboard on a
focused control to change a value; wheel inside an open combo list scrolls
that list.

Runtime paths can be overridden with `state_path`, `log_dir`, `queue_path`,
`events_path`, `paused_flag` (blank = next to the config).
Installed mode keeps state in `%APPDATA%\Zabra`; a `portable.flag` next
to the exe (or pre-existing state) keeps everything next to the config.

## Buttons

| Button | Action |
|---|---|
| Pause / Resume | Toggle persistent pause |
| Pause now | Pause + stop current encode (stays queued) |
| Stop/Start watching | Toggle scanning (encodes continue) |
| Scan now | Immediate scan |
| Add file... | Queue one local video |
| Add folder... | Queue every video in a folder, including subfolders (Incomplete folders are skipped) |
| Retry failed | Clear failed entries and rescan |
| Open Output | Open the output folder |
| Settings... | Edit settings, autostart, re-run setup wizard |

## CLI extras

```
zabra.py --selftest
zabra.py --once "FILE"        # real pipeline; use only with a sandbox config
zabra.py --config PATH        # alternate config (or ZABRA_CONFIG)
zabra.py --install-autostart
zabra.py --remove-autostart
```

Testing only: `ZABRA_FAKE_NOW=YYYY-MM-DDTHH:MM:SS` fakes the clock;
`ZABRA_NO_TOAST=1` suppresses toast calls.

## Files

```
Zabra\
  zabra.py            pipeline + app entry point
  hb_backend.py             encoder engine boundary (CLI, presets, progress)
  platform_ops.py           OS seam (Recycle Bin, toast, autostart)
  wizard.py                 first-run setup wizard
  pyside6_gui.py            PySide6 GUI layer
  presets\zabra-standard.json   factory encode profile
  config.default.json       neutral factory config template
  run.bat / run_debug.bat / build.ps1 / make_shortcut.ps1
  config.json state.json queue.json events.jsonl paused.flag
  logs\ backups\
  docs\development.md       architecture, tests, pitfalls
```

## Development & testing

See [docs/development.md](docs/development.md) and
[CONTRIBUTING.md](CONTRIBUTING.md). Tests use temporary folders and
synthetic media — never against a real library.

Run the tests with:

```
python -m pip install pytest PySide6
set QT_QPA_PLATFORM=offscreen
python -m pytest tests -q
```

## FAQ

- **SmartScreen/antivirus warning?** Early builds are unsigned. Verify the
  source, build it yourself, or wait for signed releases. Code signing is on
  the roadmap.
- **Where do my files go?** Watch folder → renamed at the watch root (unless
  turned off) → verified encode in the output folder. The original is removed
  only after a good, smaller encode, to the Recycle Bin or a chosen folder.
- **Why was an encode refused?** The built-in encoder or factory preset is
  missing or damaged. Zabra never falls back to another copy.
- **macOS/Linux?** Not yet. Windows-first; the platform seam
  (`platform_ops.py`) exists to make a port possible later.

## Licence and third-party software

Zabra is licensed under Apache-2.0. It bundles HandBrakeCLI 1.11.2 (GPLv2),
renamed to ZabraEncoder.exe with only its Windows version-resource text
changed. See [NOTICE](NOTICE), [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)
and [SOURCE-OFFER.md](SOURCE-OFFER.md). No endorsement by the HandBrake
project is implied.
