# Zabra v0.3.0 — Packaging Acceptance Record

Date: 2026-11-21. Clean-VM acceptance DEFERRED (route 4): run the
checklist at the bottom before public launch (Phase 4).

## Local verification — ALL PASS

| Check | Result |
|---|---|
| Packaged exe `--selftest` (dist_product\Zabra) | exit 0, failures: 0 — bundled backend + factory preset resolved with no tools/ present |
| Frozen exe real encode (`--config test_sandbox\config.bundled.json --once`, blank CLI/preset fields) | RESULT: success; per-file log shows `_internal\backend\HandBrakeCLI.exe`, `zabra-standard.json`, "Zabra Standard", JSON Progress blocks; output file produced |
| Silent install (`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS=`) | rc 0; `%LOCALAPPDATA%\Programs\Zabra` created |
| Installed exe `--selftest` | exit 0, failures: 0 |
| Silent uninstall | install dir + Start Menu group removed; dev Startup shortcut untouched (registry-gated removal) |
| Portable zip: extract + `portable.flag` + selftest | exit 0, failures: 0 |
| Compliance files in package | 12/12: LICENSE, NOTICE, THIRD-PARTY-NOTICES.md, SOURCE-OFFER.md, config.default.json, presets/zabra-standard.json, backend/HandBrakeCLI.exe, backend/doc/{COPYING,LICENSE,AUTHORS.markdown,THANKS.markdown}, icon.ico, assets/ logo PNGs |
| Windows Defender custom scan (installer + packaged exe) | no threats |
| Source-offer URL (upstream tag 1.11.2 tarball) | resolves (302 → codeload) |
| Dev regression after DATA_DIR/bundled_cli changes | contract 12/12, sandbox selftest 0 failures, pyflakes clean (5 modules) |

## Artifacts (local; uploaded at launch)

- `dist_product\Zabra-Setup-0.3.0.exe` — 54,102,600 bytes
  SHA-256 `498ccbc129f63e09b0df015f3f427a3411f71c848a635d5eb495bbe7d500d240`
- `dist_product\Zabra-0.3.0-portable.zip` — 75,604,398 bytes
  SHA-256 `76960a4445012e3ffbc3a159415d361018171d22b6f0619eb73cfcf719d79813`
  (Rebuilt 2026-11-21 with `make_portable_zip.py`: deterministic forward-slash
  entries + CRC check. The earlier Compress-Archive build was inspected and had
  0 backslash entries on this machine, but zipfile removes any PowerShell-
  version dependence. Independent bsdtar extraction + extracted-exe selftest:
  PASS.)
- Full sums: `dist_product\SHA256SUMS.txt`

## DEFERRED — clean-VM acceptance (run before launch)

Fresh Windows 11 VM (VirtualBox 7.1.8 on the dev PC; no VMs created yet).
No Python, no separate encoder install; standard (non-admin) user.

1. Install `Zabra-Setup-0.3.0.exe` → first-run wizard completes.
2. "Add file…" a sample clip → encode runs on the bundled CLI → progress
   moves → output plays.
3. Watch-folder mode: drop a clip in the chosen folder → auto
   rename/queue/encode/size-check.
4. Pause now / resume; close mid-encode → item stays queued and resumes on
   restart.
5. Uninstall → no orphan processes; media untouched; user data kept unless
   the removal checkbox is used.
6. Portable zip on a second clean VM → same results without installing.

Record results here when executed.
