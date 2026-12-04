# Zabra — Development Guide

## Bundled encoder name (reproduce the binary)

The reference `tools\HandBrakeCLI\HandBrakeCLI.exe` is never edited. Both
build scripts call `build_encoder.ps1`, which downloads rcedit v2.0.0 into
the gitignored `build-tools\` folder (SHA-256
`3e7801db1a5edbec91b49a24a094aad776cb4515488ea5a4ca2289c400eade2a`), copies
the reference exe to `ZabraEncoder.exe`, and changes only version strings:
FileDescription/ProductName "Zabra Encoder", InternalName "ZabraEncoder",
OriginalFilename "ZabraEncoder.exe", CompanyName "Zabra (based on HandBrake)",
FileVersion/ProductVersion 1.11.2. No code, data, icon or copyright text is
touched; the original Authenticode signature is expected to become invalid.
The dev build stages `tools\ZabraEncoder.exe`; the product spec stages
`build-tools\encoder\ZabraEncoder.exe` and bundles only that file as
`backend/ZabraEncoder.exe`.

## Architecture

| Module | Role |
|---|---|
| `zabra.py` | Pipeline + Runner: scan → name → move → queue → encode → size-check → cleanup; config; events; selftest; `main()` |
| `hb_backend.py` | HandBrake boundary: CLI discovery, capabilities probe, preset resolution, encode subprocess lifecycle, `ProgressParser` (JSON + text fallback), child termination; shared basics (`APP_DIR`, time/json helpers, `sanitize_filename`) |
| `platform_ops.py` | OS seam: Recycle-Bin deletion, toast notifications, per-user autostart (Windows implementations; a macOS/Linux port swaps this module) |
| `wizard.py` | First-run setup (`QWizard`); `collect_config()` is a pure, unit-testable function |
| `pyside6_gui.py` | Main window + settings dialog (PySide6); receives the `zabra` module as its `api` |
| `presets/` | `zabra-standard.json` (always used); the legacy personal preset file (filename unchanged) is an archive, never read by the app or bundled |

## CPU usage (Encoding speed)

`cpu_usage` is the only user-facing CPU setting (`low`/`medium`/`high`/`max`,
default `medium`). `load_config()` normalises a missing or invalid value to
`medium`. `hb_backend.cpu_profile(level, cores=None)` is the single mapping to
SVT-AV1 `lp = round(cores * fraction)`, clamped to `[1, cores]`, plus the
Windows process-priority class for the `Popen` creationflags. Low/Medium use
BELOW_NORMAL, High/Max use NORMAL. `--encopts` also carries
`matrix-coefficients=1` (BT.709 colour fix) because it overrides the preset's
`VideoOptionExtra`; the factory preset no longer contains `lp=3`. The full
command is logged to `log.info` and to `logs\handbrake\<name>.log`.

`hb_backend.scan_source_color(cli, src)` runs the bundled CLI with
`--scan --json -i SRC` (hidden, stdlib `subprocess`, timeout). `parse_scan_color()`
reads the `JSON Title Set:` object with `json.JSONDecoder().raw_decode()` and
extracts `Color.Primary/Transfer/Matrix` plus any HDR flags; any failure returns
`{}`. `color_encopts(source_info)` is the only colour decision: it returns
`matrix-coefficients=1` for SDR/unknown (logged "SDR: tagging BT.709") and `''`
for PQ/HLG/BT.2020 (logged "HDR/BT.2020: passing source colour through").
`build_command()` joins that with `cpu_profile()['encopts']` (just `lp=N`), so
the CPU level and colour tag are independent. Tests:
`py -3 tests\test_color_tags.py`.

## Encode options

`hb_backend.encode_options_args(cfg)` is the ONLY place config becomes
HandBrakeCLI override arguments; it sits beside `cpu_profile()`. Values are
validated by `normalize_encode_options()` (defaults in
`ENCODE_OPTION_DEFAULTS`, allowed values in `ENCODE_OPTION_CHOICES`), also
called from `load_config()` so old/invalid configs become safe defaults.
`scan_source()` runs one hidden `--scan --json` call for colour and track
info; `encode_options_args(cfg, source)` uses it for language filters,
forced-only subtitles and MP4 subtitle safety. Mappings: max resolution ->
`--maxWidth/--maxHeight` (no upscaling; factory preset uses 0 = same as
source), quality -> SVT-AV1 RF 34/30/26 via `--quality`, speed ->
`--encoder-preset` 8/6/4,
audio -> copy mask + AAC fallback or stereo AAC with `--ab`/`--mixdown`,
subtitles -> `--all-subtitles`/explicit `-s` indexes/forced-track indexes
(never burned), container -> `-f av_mkv|av_mp4` with MP4-safe audio mask,
`--no-multi-pass` always (SVT-AV1 RF ignores multi-pass), deinterlace -> `--decomb` or
`--no-decomb --no-deinterlace`. Chapters, metadata and HDR dynamic metadata
passthrough are always passed. `output_extension()` keeps `.mkv` unless MP4
is selected; `encode_options_summary()` feeds the Activity line. The full
command (options + single `--encopts`) is logged per encode. Tests:
`py -3 tests\test_encode_options.py` and
`py -3 tests\test_gui_options.py` (offscreen round-trip).

Settings and the wizard store only the level string. Config changes reach the
next encode through `Runner.update_config()` (`self.pipe.cfg = cfg`); a running
child is never restarted, and the Settings card shows "Applies to the next
file." while one is running. `Pipeline` emits an Activity line
`Encoding at <Level> CPU: <name>` when an encode starts.
Tests: `py -3 tests\test_cpu_usage.py`.

Dependency rule: `hb_backend` and `platform_ops` never import `zabra`
(no cycles). `zabra` re-exports their public names so GUI/selftest call
sites stay stable. GUI-only re-exports use explicit attribute assignment
(pyflakes flags unused from-imports, not assignments).

## Setup

- Python 3.12+ (tested on 3.14). `pip install PySide6 pyinstaller pyflakes`.
- HandBrakeCLI for dev lives in `tools\HandBrakeCLI\` (gitignored; official
  release binary, currently 1.11.2).
- Run: `run.bat` (console), `run_debug.bat`, or `py -3 zabra.py`.
- First run with no config launches the setup wizard.

## Config & state

- `DEFAULT_CONFIG` = factory defaults: home-based paths, watch folders only,
  `hb_json_progress` ON; the factory preset is fixed in the backend.
- Old `preset_file` / `preset_name` keys are dropped by `load_config()`;
  `preset_path()`, `preset_exists()` and `build_command()` always use
  `presets/zabra-standard.json` / `Zabra Standard`.
- Source/dev mode: runtime state next to the config file.
- Frozen installed mode: `%APPDATA%\Zabra` — unless `portable.flag` exists
  next to the exe or pre-existing `state.json`/`queue.json` sit next to the
  config (existing installs never migrate silently).
- `config.default.json` is the neutral factory template shipped in packages.

## Tests

- One-process pytest suite, offscreen with a temp `APPDATA`/`LOCALAPPDATA`:
  `QT_QPA_PLATFORM=offscreen python -m pytest tests -q`.
- Selftest with a temp config: `python zabra.py --config <temp-config.json> --selftest`.
- Some integration tests use optional local fake-CLI fixtures under an untracked
  `test_sandbox\` folder and skip when absent.

- The Recycle hook lives at `platform_ops._RECYCLE_HOOK` (selftest/smoke set it
  to a sandbox bin mover; never the real Recycle Bin in tests).

## Pitfalls (learned the hard way)

- `HandBrakeCLI --json` emits prefixed MULTI-LINE blocks (`Progress: {…}`),
  not JSON Lines. Strip the `Progress: ` prefix before `json.loads`;
  `Working.Progress` is a 0..1 fraction; overall = ((Pass-1)+Progress)/PassCount.
  MUXING/WORKDONE blocks carry no `Working` dict. JSON mode emits zero
  `Encoding: task` text lines.
- Fake CLI must be a onedir exe: `.bat`/`py` chains deadlock when the child
  exits with `STATUS_CONTROL_C_EXIT` (0xC000013A) under piped stdout +
  CREATE_NO_WINDOW (cmd's "Terminate batch job?" prompt). MSYS bash maps that
  code to 130 and truncates others to the low byte — probe exit codes via
  native Python, not bash `$?`.
- Never run PowerShell/WMI from a captured subprocess on Windows (hangs,
  pipe outlives the timeout kill). Use `tasklist`/`taskkill`, or file-redirect
  PowerShell output.
- `importlib`-spec loaders (harnesses) need `sys.path.insert(0, ROOT)` before
  `exec_module` once logic is split into sibling modules.
- `--json` is logging-only and `hb_json_progress: false` forces the legacy
  text command. The `--encopts` value now comes from
  `hb_backend.cpu_profile(cfg["cpu_usage"])`, not a constant or the preset.

## Build

- Personal/dev exe: `build.ps1` (onefile; refuses while the app is running;
  backs up the old exe to `backups\`). Verify a rebuilt exe with
  `Zabra.exe --selftest` (exit 0).
- Product package: `powershell -ExecutionPolicy Bypass -File build-product.ps1`
  (run from bash: `echo YES | powershell ...` — Read-Host ignores piped stdin
  under CREATE_NO_WINDOW). Produces in `dist_product\` (gitignored):
  `Zabra\` (onedir package), `Zabra-<ver>-portable.zip` (with
  `portable.flag`), `Zabra-Setup-<ver>.exe` (Inno Setup, per-user, no
  admin), `SHA256SUMS.txt`.
- Portable zip: `make_portable_zip.py` (stdlib zipfile, `as_posix()` arcnames,
  asserts no backslash entries, CRC `testzip`). Never `Compress-Archive` for
  distributable zips — PS 5.1 separator behavior varies by module version and
  backslash entries break macOS/Linux extraction.
- `Zabra.product.spec`: onedir, UPX OFF, bundles `backend/HandBrakeCLI.exe`
  + `backend/doc/` license texts + `presets/zabra-standard.json` +
  LICENSE/NOTICE/THIRD-PARTY-NOTICES/SOURCE-OFFER/config.default/icon and
  `assets/` logo PNGs + wizard bitmaps.
  PyInstaller 6 puts datas in `_internal/` — `hb_backend.DATA_DIR`
  (`sys._MEIPASS`) resolves them; `bundled_cli()` is the only CLI resolver and
  accepts no config/PATH/installed-copy fallback. `require_cli()` verifies the
  bundled version before every encode and refuses with a clear message.
- Inno Setup 6 compiler: `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`
  (winget JRSoftware.InnoSetup). Installer autostart is task-gated via an HKCU
  registry flag so uninstall never removes a dev/other Zabra's shortcut.
- Package verification battery (see docs/acceptance-v0.3.md): packaged-exe
  selftest; frozen-exe `--once` with `test_sandbox/config.bundled.json`
  (blank CLI/preset → bundled backend + factory preset); silent install →
  installed selftest → silent uninstall; portable zip extract + selftest;
  Defender custom scan; compliance file checklist.
- Clean-VM acceptance is DEFERRED to pre-launch (VirtualBox 7.1.8 available,
  no VMs yet); checklist in docs/acceptance-v0.3.md.

## Safety invariants (never break)

Recycle Bin only (no permanent deletes of media); ebook/document trees
untouched; `Incomplete` ignored; duplicates never deleted (CLASH logged);
in-progress downloads untouched (2-minute mtime rule + lock checks); only
Zabra's own child CLI process ever terminated; bracket-safe paths
(`-LiteralPath`, no globbing of real paths); interrupted encodes resume.

### Encoder command-line details (developers)

The exact encode command is:

    HandBrakeCLI -i SRC -o OUT.part --preset-import-file <preset.json> --preset "<preset name>" <encode options> --encopts lp=<N>[:matrix-coefficients=1] --json

`<N>` is the SVT-AV1 parallelism level chosen by the Encoding speed slider.
`matrix-coefficients=1` is a BT.709 colour-tag fix, not a CPU setting, and is
sent with every level because `--encopts` replaces the preset's
`VideoOptionExtra`. `<encode options>` are the CLI overrides mapped by
`hb_backend.encode_options_args()`; the preset file itself is never modified.
`--json` is appended when the encoder supports it (logging only, with a text
fallback).

`lp` (level of parallelism) is the knob HandBrakeCLI 1.11.2 / SVT-AV1 honours
through `--encopts`; HandBrake's generic `--threads` does not control SVT-AV1
frame parallelism. Both values scale with `os.cpu_count()` (rounded to the
nearest core, at least 1), so on a 12-thread CPU the levels use `lp=3`, `lp=6`,
`lp=9`, `lp=12`.

Before each encode Zabra scans the source with the bundled HandBrakeCLI
(`--scan --json`) and reads its colour primaries, transfer, matrix and HDR
flags. Only SDR/unknown sources get `matrix-coefficients=1` (BT.709); HDR10
(PQ), HLG and BT.2020 sources are left untagged so their colour passes through
unchanged. A failed scan falls back to SDR tagging and only logs a warning —
it never fails the encode. `lp` is applied at every level either way.
