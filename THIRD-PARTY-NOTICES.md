# Third-Party Notices

Zabra itself is licensed under Apache-2.0 (see LICENSE and NOTICE).
The distributed package bundles the following third-party components.

## HandBrakeCLI 1.11.2 (bundled encoding engine)
- License: GNU GPL Version 2 (most files; some components GPLv2+, LGPLv2.1+, BSD/MIT/X11-style).
- Bundled binary: `backend/ZabraEncoder.exe` (HandBrakeCLI 1.11.2 renamed).
  On 2026-11-30 only Windows version-resource text was changed (file name,
  description, product name); no program code was changed.
  SHA-256: `9664c09dd5c5b5a52fd6e2849366b3c86c221b4f63bd8eacec73a3c95bb647ec`
- License text: `licenses/GPL-2.0.txt` (also shipped as `backend/doc/COPYING`), `backend/doc/LICENSE`,
  `backend/doc/AUTHORS.markdown`, `backend/doc/THANKS.markdown`.
- Corresponding source: https://github.com/HandBrake/HandBrake/tree/1.11.2
  (mirror: https://github.com/KarmanPrime/HandBrake). See SOURCE-OFFER.md.
- Zabra invokes ZabraEncoder.exe (HandBrakeCLI 1.11.2) as a separate process.
  It does not link libhb; Zabra is a separate work, not a derivative of HandBrake.
- Attribution: "Encoding powered by HandBrake" — no endorsement implied.

### Libraries inside the bundled encoder

HandBrakeCLI 1.11.2 statically includes the following third-party libraries
(confirmed present in the binary), each under its own licence. The combined
encoder binary is distributed under GPL-2.0 (corresponding source: see
SOURCE-OFFER.md).

| Component | Licence |
| --- | --- |
| FFmpeg 8.x libraries (libavcodec, libavformat, libavfilter, libavutil, libswresample, libswscale) | LGPL-2.1-or-later (built with GPL parts enabled, so GPL-2.0-or-later as used) |
| x264 | GPL-2.0-or-later |
| x265 | GPL-2.0-or-later |
| SVT-AV1 4.1.0 | BSD-3-Clause-Clear, plus the Alliance for Open Media Patent License 1.0 |
| dav1d | BSD-2-Clause |
| libvpx | BSD-3-Clause |
| Opus | BSD-3-Clause |
| libvorbis / libogg | BSD-3-Clause |
| libtheora | BSD-3-Clause |
| LAME (libmp3lame) | LGPL-2.0-or-later |
| Speex | BSD-3-Clause |
| libass | ISC |
| FreeType | FreeType License (FTL) or GPL-2.0 |
| HarfBuzz | MIT (Old MIT) |
| libbluray | LGPL-2.1-or-later |
| libdvdread / libdvdnav | GPL-2.0-or-later |
| libjpeg-turbo | IJG / BSD-3-Clause / zlib |
| zlib | zlib |
| bzip2 | bzip2-1.0.6 |
| libxml2 | MIT |
| zimg | WTFPL |
| libdovi (Dolby Vision metadata) | MIT |
| HDR10+ (hdr10plus) parser | MIT |
| Intel oneVPL dispatcher (libvpl) | MIT |
| AMD AMF headers | MIT |
| NVIDIA nv-codec-headers | MIT |

This list was compiled from the HandBrake 1.11.2 source tree (contrib/) and the bundled binary; the authoritative licence texts are in the HandBrake source at tag 1.11.2 and in backend/doc/.

## PySide6 / Qt 6 (GUI framework)
- Versions and licences: PySide6 6.12.0 and Shiboken6 6.12.0 (LGPL-3.0-only), Qt 6.12.0 (LGPL-3.0-only).
- Bundled Qt modules: Qt Core, Gui, Widgets, Svg, Network and OpenGL plus their platform/image-format/style plugins. Qt Virtual Keyboard (GPL-3.0/commercial only), Qt Quick, Qt QML and Qt PDF are deliberately excluded from the package.
- Distribution requirement: Qt libraries must remain replaceable by the user.
  Zabra ships as a PyInstaller **onedir** package with loose Qt DLLs in `_internal/`
  (never onefile), satisfying the LGPL relinking requirement.
- Full texts: `licenses/LGPL-3.0.txt` and `licenses/GPL-3.0.txt`
  (LGPLv3 incorporates the GPLv3 terms). Upstream references:
  https://www.gnu.org/licenses/lgpl-3.0.html , https://doc.qt.io/qt-6/lgpl.html .
- Upstream source: https://download.qt.io/official_releases/qt/6.12/ and
  https://code.qt.io/cgit/pyside/pyside-setup.git/ .

## Python 3.14 (embedded runtime)
- License: PSF License Agreement (permissive). Full text: `licenses/Python-PSF.txt`
  (https://docs.python.org/3/license.html). Bundled via PyInstaller.

## PyInstaller (build tool only, bootloader bundled)
- License: GPL with bootloader exception (the bootloader may be distributed
  under the exception; bundled apps are not required to be GPL).
  Full text (including the Bootloader Exception): `licenses/PyInstaller-COPYING.txt`
  (https://pyinstaller.org/en/stable/license.html).
