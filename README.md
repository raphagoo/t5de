# T5DE

![T5DE Workflow](https://github.com/raphagoo/t5de/actions/workflows/t5de.yml/badge.svg)
[![](https://dcbadge.vercel.app/api/server/5zkJuKZVTK?style=flat)](https://discord.gg/5zkJuKZVTK)

A modified IMVU client that unlocks useful features.

**Features**

*Classic client fixes*

* Unlocked photo mode (including `*hiressnap` and `*hiresnobg`) in shop
* New room filters: 'Non-Empty' and '1 Person'
* Use any product with `*use <id>` command
    - Note: Only other users with modified clients will see clothes
    worn this way. Furniture can be seen by mobile users as well.
* 60 FPS frame rate by default, with a Frame rate choice in Settings > Advanced (30 / 60 / 120 / 240 FPS): the frame step, the animation step and the step counter move together so animations keep their normal speed, and the camera's easing and chase are rescaled so it moves at the same 30 FPS speed at any rate
* Animation speed slider in Settings > Advanced
* Drops to 15 FPS while IMVU is minimised or another window is in front (Settings > Advanced)
* Room radios stay off until you press play
* Access Pass products and outfits stay visible and wearable in non-AP rooms
* Removed IMVU tracking features
  - Stop IMVU from fingerprinting your device
  - Stop crashes from sending reports to IMVU
  - Stop activity reports (rooms visited, seats, modes, time in rooms, memory use); turn them
    back on with Settings > General > Send usage data to IMVU
* `IMVULog.log` no longer contains your login keys or the text of chats, whispers and IMs
* Memory use in the title bar (Settings > Advanced), with a warning before the 4 GB limit
* Removed annoying 'Shop Together' upsell ads
* See AP products regardless of status

*Live rooms*

* Join a live room as a presenter, next to the normal chat rooms
* Live rooms appear in the chat-rooms list with live occupancy, and open from a room card
* A full room says so, and can join by itself when a seat opens
* Live-room chat and whispers, reaching Desktop/mobile users and their replies coming back
* Room-card occupants: name, country flag and seat, refreshed from the room every time the
  card opens — including after closing and reopening the chat-rooms tab
* Live-room invitations land in the notification center (sound, Join button)
* Your outfit and seat are re-announced when somebody joins, so late joiners see you dressed

*Caching*

* Outfit textures are announced only when they change, instead of every minute
* The texture cache is pruned least-recently-used instead of oldest-first, so nothing you
  actually wear is thrown away
* It lives next to your IMVU data (`%APPDATA%\IMVU\AssetCache`) instead of Windows'
  Temporary Internet Files, where Storage Sense and the 330 MB Internet cache limit could
  delete it, and it is allowed 2 GB instead of 250 MB

# Install

Download the latest release from the [Releases](https://github.com/raphagoo/t5de/releases)
section and run `T5DE-*.exe`.

# Build

You can also build the client yourself by cloning the repository.

**Requirements**

* Python 2.7
* NSIS

**Building**

```
python -m pip install -r requirements.txt
python -m t5de --patch
python scripts/check_build.py IMVUClient
makensis ./scripts/install.nsi
```

`--patch` downloads and installs IMVU 554.10, copies it to `./IMVUClient`, and patches it.

**Installing**

Run the generated `T5DE-*.exe`

**Verified at build time**

`scripts/check_build.py` fails the build (and CI runs it) when:

* `IMVUClient.exe` is not a 32-bit `LARGEADDRESSAWARE` image. IMVU's own binary ships with
  that flag set, which is what gives the 32-bit client ~4 GB of address space instead of
  2 GB; it matters once several live rooms are open. T5DE never rewrites the executable:
  the file is catalog-signed, so changing a byte makes Windows treat it as an unrecognized
  app and ask for elevation. The check exists so a release cannot silently lose the flag.
* a whole-module patch is missing from `library.zip`, or an interface file in
  `imvuContent.jar` does not match `t5de/sources`.

# Development

**Patches**

The client is modified using a patch system. Patches are stored in the `patches` directory.

There are currently three types of patches:

* `interface` - Patches the interface, any HTML, CSS, or JS files which affect the UI
* `python` - Patches the actual client Python code, any Python files which affect the client
* `checksum` - Patches the checksums of the client files, used to bypass the client update system

**Patching**

Writing a patch is as simple as creating a new file in the `patches` directory.

Your patch must inherit from either `InterfacePatch`, `PythonPatch`, or `ChecksumPatch`
depending on the type of patch you are writing. You may also inherit from `Patch` if you want to create a custom patch type.
Theoretically you could even inherit from multiple patch types, but make sure to call `super()` in the correct order.

**Whole-file patches**

Features that rewrite most of a file are kept in full under `t5de/sources` and installed by
`KitPythonPatch` / `KitInterfacePatch` instead of as line replacements. See
[`t5de/sources/README.md`](t5de/sources/README.md) for the layout and the list of modules.
