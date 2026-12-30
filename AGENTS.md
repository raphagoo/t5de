# AGENTS.md — context for working on T5DE

T5DE is a modified **IMVU Classic** client (currently **554.10**, Python 2.7) shipped as a
Windows NSIS installer. This file is the orientation for the next session: where things are,
how the patcher works, how to build/release, and the non-obvious traps.

## IMPORTANT: test locally first, release only when Dev says so

1. **Apply every change to the installed T5DE client first** (`%LOCALAPPDATA%\IMVUClient`), so
   Dev can test it for real. IMVU must be fully closed. Back up the files being replaced to
   `_t5de_backup\pre-<version>` and keep the `_t5de_kit` sources in sync.
2. **Never release on GitHub until Dev explicitly says to.** Releasing means pushing or
   merging to `master`, creating or moving a version tag, and creating or editing a GitHub
   release. Passing tests, a green build or "it works" is not permission to release.
3. Permission covers that one release only. Ask again for the next one.

Work in progress may go on a separate branch (CI then makes a test build without a release).

## Where things are

| thing | where |
|---|---|
| repo | `C:\Users\rapha\t5de` (GitHub `raphagoo/t5de`, branch `master`) |
| installed T5DE client | `%LOCALAPPDATA%\IMVUClient` |
| working kit inside the client | `%LOCALAPPDATA%\IMVUClient\_t5de_kit` (`apply.py`, `apply_ui.py`, `verify.py`, `cache_policy.py`, whole-file `patches/` + `ui/`) |
| scratch / decompiled sources / tests | `%LOCALAPPDATA%\IMVUClient\_t5de_work` (`src`, `src_55410`, `ver55410`, `rt`, `test_*_py.py`, `test_*_js.js`) |
| backups | `%LOCALAPPDATA%\IMVUClient\_t5de_backup` (`*.orig`, `554.8-final`, `pre-1.4.3`, `kit-leftovers`) |
| official IMVU Classic install | `%APPDATA%\IMVUClient` (build source: `Client.CLIENT_PATH`) |
| Python 2.7 | `C:\py27\python.exe` |
| NSIS | `C:\Program Files (x86)\NSIS\makensis.exe` |

The **repo is the source of truth**. `_t5de_kit` is a mirror used for incremental patching of
the installed client; when you change one of the 9 whole-file modules or 8 interface files,
change it in `t5de/sources/` **and** copy it to the matching `_t5de_kit/patches` or
`_t5de_kit/ui` file (the kit's `verify.py` compares the jar entries to `ui/` byte-for-byte).

## Repo layout

- `t5de/Client.py` — download the IMVU installer, automate install, copy `%APPDATA%\IMVUClient`
  to `./IMVUClient`, remove `devicefingerprint.exe`, run the patchers.
- `t5de/patchers/` — `InterfacePatcher` (jar), `PythonPatcher` (library.zip, decompiles each
  target `.pyo`, applies patches, recompiles), `ChecksumPatcher` (`checksum.txt` skip lines),
  `BinaryPatcher` (fixed-offset byte patches, verifies expected bytes, writes `t5de-binary.json`).
- `t5de/patches/python/*.py` — line patches (search a line by regex, replace); one class per
  feature, imported in `patches/python/__init__.py`.
- `t5de/patches/interface/*.py` — line patches on jar JS/HTML/CSS.
- `t5de/patches/checksum/SkipChecksumPatch.py` — removes checksum.txt lines for
  library / imvuContent / devicefingerprint / zero.dll.
- `t5de/patches/binary/FrameRatePatch.py` — patches `zero.dll` frame-step values.
- `t5de/sources/python/` — whole-file Python module replacements (9 modules: ChatGateway,
  StateBroadcaster, meet, MQManager, ChatRoomsMode, HasSessionWindow,
  StandardGeckoListener, servereventtransport, fs/windows). Installed by `KitPythonPatch`.
- `t5de/sources/interface/` — whole-file jar replacements (8 files: chat_rooms
  ChatRoomsMode.js / ChatModeAllRooms.js, room_card roomCard.js / css / index.html,
  notification_center NotificationCenterTool.js / index.html / style.css). Installed by
  `KitInterfacePatch`.
- `t5de/sources/runtime/cache_policy.py` — copied to `_t5de_kit/cache_policy.py`.
- `scripts/` — `check_build.py` (fails a build: no LAA, missing modules/markers, UI mismatch,
  no cache helper), `install.nsi` (NSIS, installs to `%LOCALAPPDATA%\IMVUClient`),
  `decompile.py`, `version.py`, `devicefingerprint.pyd` (T5DE's replacement).
- `VERSION` = IMVU version (`554.10`); `t5de/version.py` = T5DE version (`1.4.7`).

## Build

```powershell
# In the repo dir. IMVU_VERSION/T5DE_VERSION/APP_VERSION are read by build + installer.
# The full CLI installs IMVU (autogui), copies it and patches it:
$env:IMVU_VERSION = (Get-Content VERSION -Raw).Trim()
$env:T5DE_VERSION = "1.4.6"; $env:APP_VERSION = "1.4.6-$env:IMVU_VERSION"
& C:\py27\python.exe -m t5de --patch
& C:\py27\python.exe scripts\check_build.py IMVUClient
Push-Location scripts; & "C:\Program Files (x86)\NSIS\makensis.exe" install.nsi; Pop-Location
# -> ..\T5DE-<APP_VERSION>.exe
```

If IMVU 554.10 is already installed in `%APPDATA%\IMVUClient`, you can skip the download/install
and run `t5de.Client(version='554.10', cwd=repo)` → `.copy()` →
`.patch(patchers=[InterfacePatcher, PythonPatcher, ChecksumPatcher, BinaryPatcher])`
(the workflow does the full `--patch` via CI on `windows-latest`).

## Release

1. Bump `t5de/version.py`.
2. Commit, push `master`, then push an **annotated** tag (no `v` prefix, e.g. `1.4.6`).
3. The `.github/workflows/t5de.yml` workflow runs on the tag, builds `T5DE-<ver>-<imvu>.exe`
   and `softprops/action-gh-release@v2` creates the GitHub release with that asset.
4. Set the release title/notes afterwards:
   `gh release edit 1.4.6 --title 'T5DE 1.4.6 (IMVU 554.10)' --notes-file notes.md`.
   Convention: title `T5DE X.Y (IMVU 554.10)`, intro with the installer name and
   `%LOCALAPPDATA%\IMVUClient`, then feature sections, then "Everything from X.Y-1".
5. Copy the installer to `%USERPROFILE%\Downloads` too.
6. The client must be **closed** to write `zero.dll`/`library.zip`/jar in the local install
   (empty `Get-Process -Name IMVUClient`). The official installer auto-starts a client after
   install — stop it. Long-running client holds `zero.dll` and the jar open.

## FPS system (as of 1.4.6)

IMVU's 30 FPS step is baked into `zero.dll` in three places that must move together:

| value | offset (file) | 30 | 60 |
|---|---|---|---|
| `millisecondsPerFrame` (`?millisecondsPerFrame@@3IB`, IN .rdata) | 0x29C0C | u32 33 | 16 |
| `secondsPerFrame` (`?secondsPerFrame@@3MB`, IN .rdata) | 0x29C10 | f32 1/30 | 1/60 |
| `FrameIntervalMaker` literal (in `getFrameInterval`/`getSeconds`) | 0x29DD4 | f32 33.0 | f32 16.0 |

`FrameRatePatch` (BinaryPatch) patches all three at build time to 60 FPS. The two globals are
also exported data symbols: `GetProcAddress(GetModuleHandleW('zero.dll'), '?millisecondsPerFrame@@3IB')`
(and `?secondsPerFrame@@3MB`) gives their runtime addresses; the literal is `base + 0x2B3D4`
(RVA). There is no env/pref in stock for this.

**Settings → Advanced → Frame rate** (30 / 60 / 120 / 240) is new: a `frameRateLimit`
preference is registered in `imvu/prefs/__init__.py` (a tuple pref → `menu_type` `select`,
values are strings `'30'|'60'|'120'|'240'`, default `'60'`), and
`settings/SettingsController.js` pushes `{name:'frameRateLimit'}` into `section_advanced`
(both via line patches: `FrameRatePrefPatch`, `AnimationSpeedPatch` ADD_FRAME_RATE_SELECT).
`ChatGateway.apply_frame_rate()` runs at login and on `PrefChanged-frameRateLimit`:
it writes ms = 1000 // fps, seconds = ms/1000 and literal = ms into the loaded zero.dll
(`VirtualProtect` + `memmove`, since the globals are in read-only `.rdata`), and logs
`t5de: frame rate set to N fps (M ms/frame)`.

**Camera speed**: `CameraController::step` eases per frame with absolute constants:
0.4 for heading/pitch/zoom/position and 0.1 for focus, plus a 59-frame chase counter. At
higher FPS the camera would move proportionally faster. `apply_frame_rate()` rescales:
`f(rate) = 1 - (1 - f30) ** (30 / rate)` and chase `= round(59 * fps / 30)`. It redirects the
five absolute operands in `SceneWindow.dll` (file offsets 0x57434, 0x574C8, 0x5755C, 0x575EA
→ 0.4 slot; 0x56F23 → 0.1 slot) to an 8-byte `ctypes` buffer and rewrites the three chase
immediates (0x55184, 0x5520A, 0x56872) in place — all in memory at runtime (ASLR-safe,
module base + offset). At 30 FPS the factors equal stock values.

`zero.dll` is checksummed → `SKIP_ZERO` removes its line from `checksum.txt`.
The 1.4.6 release is the **single** release that carries all of this.

## Other runtime tweaks in ChatGateway (whole-file source)

- `set_live_rest_context()` + login hook in `setAuthData()`: starts live room prefetch, invite
  watcher, `tune_asset_cache()`, `start_cache_maintenance()`, `apply_frame_rate()`,
  `watch_frame_rate_pref()`, `log_patch_health()`.
- Live rooms: `StateBroadcaster` handles `scene_state_mount` (roster/looks/seats) and
  `audience_state_mount` (viewers); `ChatRoomsMode.t5de_live_occupancy` (audience counts
  shown on tiles); room card gets `t5deOccupants` (presenters + viewers `presenter:false`),
  `capacity` counts presenters only.
- `MQManager` commands: `/cache`, `/roster`, `/imrpc`, `/chatprobe`, `/wprobe`, `/w`,
  `/whisper`, `/r`, etc. Whisper chat goes through `_t5de_handle_chat` in StateBroadcaster.
- `imvu/fs/windows.py` moves the asset cache to `%APPDATA%\IMVU\AssetCache`; `cache_policy.py`
  prunes it (config `%APPDATA%\IMVU\t5de_cache_policy.json`).

## Tests / verification

- `C:\py27\python.exe scripts\check_build.py IMVUClient` — LAA flag, 9 module markers, 8 UI
  files byte-identical to `t5de/sources/interface`, `_t5de_kit/cache_policy.py` installed.
- `C:\py27\python.exe _t5de_work\test_*.py` (15 suites; slice functions out of the kit
  sources with `t5de_test_support.py`; run from `_t5de_work`). JS suites:
  `test_roomcard_js.js`, `test_filters_js.js` via node
  (`C:\Users\rapha\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe`).
- Installed-client health: `C:\py27\python.exe _t5de_kit\verify.py [--quiet]`
  (`library 9/9, jar 8/8, laa yes, checksum ok, cache ok`, backups exist).
- Logs: `%APPDATA%\IMVU\IMVULog.log` (current) — grep `t5de:` lines.

## Gotchas

- **Python 2.7 and `python27.dll` shadowing**: the IMVU client folder contains a 32-bit
  `python27.dll`. If you run `C:\py27\python.exe` with cwd inside the client install, a 64-bit
  interpreter fails `import unicodedata` (and therefore xdis/uncompyle6). Run
  from the repo dir or `_t5de_work`.
- Build deps into `C:\py27`: `requests`, `beautifulsoup4`, `python-dotenv`, `autogui`
  (pulls pythonnet/pycparser), `uncompyle6`, `xdis`; xdis 4.2.4 has no 2.7.18 table — alias
  `xdis.op_imports.canonic_python_version['2.7.18'] = '2.7.17'` before importing (**see
  `t5de/patches/python/PythonPatch.py`**; it does this).
- The client's **own** files vs T5DE: `%APPDATA%\IMVUClient` is the official stock install
  used as the build source (`Client.copy()`); `%LOCALAPPDATA%\IMVUClient` is the T5DE install
  (the launcher/shortcuts point there). T5DE's installer writes `T5DE Uninstall.exe`, registry
  `HKCU\Software\T5DE` install dir; uninstall removes the whole install dir.
- `.orig` backups in the install root are made by the kit's `apply.py`/`apply_ui.py`
  (one-time); after installing a new T5DE build, delete `library.zip.orig`,
  `ui\chrome\imvuContent.jar.orig` and re-run both apply scripts to regenerate them for the
  new build (the kit's `verify.py` requires them).
- Editing an installed file while the client is running: `library.zip` is usually writable
  (zipimport), `zero.dll` and `imvuContent.jar` are locked by the running client. Patch, then
  restart the client.
- The build's `PythonPatcher` re-zips library.zip (loses original ZipInfo metadata) — fine
  for the installer, but the kit's `apply.py` preserves entries; prefer the kit for
  incremental patching of the installed client.
- Releases are created by GitHub Actions when a tag is pushed; tags on this repo have no `v`.
  Re-tagging a release means deleting the tag/release first (`gh release delete X --yes`,
  `git push origin :refs/tags/X`); `master` may need a force push if history was squashed.
- The kit's 9 python modules and 8 UI files are byte-identical in stock 554.8 and 554.10; the
  other 30-ish modules in library.zip changed upstream — the line patches were checked against
  them (all match). After a *future* IMVU update, run `python -m t5de --version <new> --diff`
  or decompile changed modules to re-check line-patch patterns.
- `_t5de_work/src_55410` etc. are decompile outputs, not sources to edit.

## Animation timing, privacy, room full, memory (1.4.6 rebuild / 1.4.7)

- `ChatGateway._apply_animation_timing()` hooks the loaded `SceneWindow.dll` (RVAs and stock
  bytes for 554.10; it logs `unexpected SceneWindow.dll bytes` and does nothing on another
  build). Log line when active: `animation timing scaled for N fps`.
- `LogPrivacyPatch` puts `t5dePrivacyFilter` in front of `xmlRpcFilter` in `imvu/log.py`, so
  every log line passes it. New log calls must not print message text: use `_t5de_hidden()`.
- `UsageDataPatch` gates `FactReporter.recordFact` on the `sendUsageData` pref (off). The
  session heartbeat is still sent, reduced to its `event_type`.
- Dialogs from any thread: `request_dialog(info, answered)`; it travels the same route as the
  live-room invite popup (notification center page -> `t5deTakeLiveInvite`).
- `keep_error_bodies()`: the stock network handler consumes the body of an HTTP 400;
  the exception now carries it as `t5de_body`.
- Memory readout = `GlobalMemoryStatusEx` virtual total/available (address space, not RAM).
- Stock leaks fixed: the inbox lists (`InboxLeakPatch`: YUI keeps every row's handlers and tooltip until purged; rebuilt
  every 5 min) and `WaitForEvent` with a timeout (`meet.py`: the waiting future stays in the event's list for good).
- `log_memory` writes `t5de: memory (MB): ...` every 5 min (address space by type, block sizes, handles) and
  `t5de: python objects: ...` every 30 min. Compare lines hours apart to see what grows.
- `scripts/test_client_features.py` runs from `check_build.py`, on Windows with a real window.
- Chat bubbles: `SceneViewer::step -> BubbleManager::step` (RVA 0x838DD) is hooked by the same
  code as the other animation timing, so they move at their 30 fps pace.
- Live-room discovery (`_t5de_resolve_chat_id`) runs for every room entered. Up to 1.4.6 it only
  ran when `_t5de_work\\version_override.txt` existed, i.e. only on the developer's PC, so live
  rooms never connected for users. `test_nothing_personal` fails the build when shipped sources
  contain a user path or a fixed customer id.
- `StateBroadcaster` sends only changed lines periodically (stock resends everything). A new arrival may not be listening
  yet when we answer the join, so the full state is repeated after 5 s and with the next periodic send. Without that the
  outfit is lost for good and they see the default body (1.4.8 and older).
- A loop section a..b shows a..b-1. Scaled to 60+ fps it ran on towards b, so held poses (b = a+1) shook and longer loops
  flashed the next pose (1.4.6 to 1.4.9). `ANIM_HOLD_SITE` keeps the extra steps on b-1.
- Ramps are lines between authored frames. Position adjusters are two-frame effects with 10-frame ramps that restart for
  ever: same weight in both frames, so they hold still; scaled ramps drew a hump per repeat and the avatar shook, once more
  per adjuster (1.4.6 to 1.4.10). `ANIM_RAMP_SITE` blends the weights of the authored frames instead.
- Background frame rate (`lowerBackgroundFps`, on): without focus for 1 s the client draws at 15 fps.
  Only the schedule changes (`ANIM_SCHEDULE_SITES` read their own millisecondsPerFrame); the
  animation clock keeps the chosen rate, because running effects were scaled for it when they
  started. Never call `apply_frame_rate()` with another rate for a temporary slowdown.
- The main loop waits a frame, then adds the *current* frame time to its schedule. Changing the frame time during the
  wait put the schedule ahead of the clock, and an unsigned compare then drew every frame at once, for good (1.4.8 ran
  uncapped after the first switch to the background). `ANIM_LOOP_SITE` restarts the schedule when it is in the future.
- `zero.dll` caps a frame at 5 animation steps. `_apply_catchup_limit()` keeps that at 165 ms, or
  120/240 fps would run in slow motion whenever the real rate drops below ~25/50 fps.
