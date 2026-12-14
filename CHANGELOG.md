# Changelog

## [Unreleased]

- Added: More > Add folder... queues every supported video file in a chosen folder and its subfolders (Incomplete folders skipped, already queued or done files ignored), with a summary in the Activity log.
- Added: All-time saved counter at the right end of the Activity bar, persisted in savings.json (backfilled from events.jsonl on first run).
- Changed: the Active/Paused status pill moved from the top-left of the header to the right button row, left of Scan now.

## [0.4.0] - 2026-12-04

### Added

- Output, Audio & subtitles and Advanced encode-option cards plus a wizard Encode options page. Resolution, quality, speed, audio, subtitles, container and deinterlace map to CLI overrides from one backend function; the preset files are untouched.
- Four-step Encoding speed slider (Low / Medium / High / Max). The level maps to SVT-AV1 `lp` scaled to logical cores plus Windows process priority; the factory preset no longer hardcodes `lp=3`. Existing configs default to Medium.
- About / licences browser with full bundled licence texts.

### Changed

- Renamed the app from MovieCanon to Zabra (settings migrate automatically from `%APPDATA%\MovieCanon`; the old folder is left in place).
- New Zabra logo across the app, installer and shortcuts; header logo enlarged; header title text removed.
- Smaller, cleaner package: unused Qt modules (Qt Quick, QML, PDF, Virtual Keyboard) are no longer bundled.
- Full third-party notices (libraries inside the bundled encoder, exact Qt/PySide6 versions) and source-offer links.
- Documentation and UI wording: Zabra now refers to the built-in encoder; brand names remain only in legal and developer notices.
- Safety release: rename/tidy is now optional; folder cleanup removes only release leftovers and leaves unknown files, subtitles, junctions and symlinks alone. The wizard requires chosen folders. Originals are removed only after a verified encode, with Recycle Bin or chosen-folder destinations and Recycle Bin safety pre-checks. Encodes wait when disk space is low without burning attempts.

### Removed

- Removed the custom HandBrakeCLI path setting: Zabra always uses its bundled HandBrakeCLI 1.11.2 (`bundled_cli()` / `require_cli()`), with no config, env, PATH or installed-copy fallback. Missing/damaged bundled encoder now refuses encodes with a clear message.
- Removed all qBittorrent integration. Zabra now encodes files dropped into a watch folder into the output folder. Existing stored credentials are left untouched on disk.
- Removed the daily summary feature.

### Fixed

- Files queued while an encode is running now appear in the queue table.
- Drag-to-reorder hint only shows on queued rows.
- Main window position and size are remembered.
- Mouse wheel over sliders, combo boxes, spin boxes and time edits now scrolls the Settings page instead of changing values; controls use StrongFocus so hover never focuses them. Combo popups keep their own wheel scrolling.
- Fixed source-resolution cap, forced-only subtitles, unmatched audio languages, MP4 audio/subtitle safety, and removed the ineffective two-pass control; encodes now always use the bundled factory preset and ignore old personal-preset config keys.

## [0.3.0] - 2026-11-21

- First standalone test build (published as a pre-release under the old name MovieCanon): bundled encoder, per-user installer, portable zip, first-run wizard.
