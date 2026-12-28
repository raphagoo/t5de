#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Sanity-check a built client before it is packaged.

Run after ``python -m t5de --patch`` and before ``makensis``:

    python scripts/check_build.py [IMVUClient]

It fails the build when:

* ``IMVUClient.exe`` is not a 32-bit ``LARGEADDRESSAWARE`` image. IMVU's own binary ships
  with the flag set, and we never rewrite the executable (patching it breaks the catalog
  signature - see the README), so a build that lost it means the copy step went wrong.
* a whole-module patch is missing from ``library.zip`` or still decompiled-looking (the
  marker string is absent).
* a whole-file interface patch is missing from ``imvuContent.jar`` or does not match the
  source byte for byte.
* the runtime helper (``_t5de_kit/cache_policy.py``) was not dropped next to the client.
"""
import os
import struct
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SOURCES = os.path.join(ROOT, 't5de', 'sources')

# module inside library.zip -> marker that must appear in the compiled module
MODULES = [
    ('imvu/gateway/ChatGateway.pyo', 't5de:'),
    ('im/StateBroadcaster.pyo', 't5de:'),
    ('im/meet.pyo', 't5de:'),
    ('imvu/mode/HasSessionWindow.pyo', 't5de'),
    ('imvu/mode/ChatRoomsMode.pyo', 't5deLiveRooms'),
    ('imvu/imq/MQManager.pyo', 't5de:'),
    ('imvu/imq/servereventtransport.pyo', 't5de:'),
    ('imvu/gecko/StandardGeckoListener.pyo', 't5deTakeLiveInvite'),
    ('imvu/fs/windows.pyo', 't5de: private asset cache'),
    # line patches whose silent failure would put credentials or tracking back
    ('imvu/log.pyo', 't5dePrivacyFilter'),
    ('imvu/account.pyo', 'sendUsageData'),
    ('imvu/prefs/__init__.pyo', 'sendUsageData'),
    ('imvu/prefs/__init__.pyo', 'showMemoryUsage'),
    ('imvu/prefs/__init__.pyo', 'lowerBackgroundFps'),
]

IMAGE_FILE_LARGE_ADDRESS_AWARE = 0x0020
IMAGE_FILE_32BIT_MACHINE = 0x0100
IMAGE_FILE_EXECUTABLE_IMAGE = 0x0002
MACHINE_I386 = 0x014C

problems = []


def check(ok, message):
    print('%s %s' % ('ok  ' if ok else 'FAIL', message))
    if not ok:
        problems.append(message)
    return ok


def exe_characteristics(path):
    """(machine, characteristics) from the PE COFF header, or (None, None)."""
    try:
        with open(path, 'rb') as handle:
            data = handle.read(0x400)
    except (IOError, OSError):
        return None, None
    if len(data) < 0x40 or data[:2] != 'MZ':
        return None, None
    offset = struct.unpack('<I', data[0x3C:0x40])[0]
    if offset + 24 > len(data) or data[offset:offset + 4] != 'PE\0\0':
        return None, None
    machine = struct.unpack('<H', data[offset + 4:offset + 6])[0]
    characteristics = struct.unpack('<H', data[offset + 22:offset + 24])[0]
    return machine, characteristics


def check_executable(install):
    path = os.path.join(install, 'IMVUClient.exe')
    machine, characteristics = exe_characteristics(path)
    if machine is None:
        check(False, 'IMVUClient.exe is not a readable PE image: %s' % path)
        return

    check(machine == MACHINE_I386,
          'IMVUClient.exe is 32-bit (machine 0x%04x)' % machine)
    check(bool(characteristics & IMAGE_FILE_EXECUTABLE_IMAGE),
          'IMVUClient.exe has IMAGE_FILE_EXECUTABLE_IMAGE (0x%04x)' % characteristics)
    # The flag IMVU ships, and the one that actually governs the 2 GB address-space limit.
    check(bool(characteristics & IMAGE_FILE_LARGE_ADDRESS_AWARE),
          'IMVUClient.exe is LARGEADDRESSAWARE (COFF Characteristics 0x%04x)' % characteristics)
    check(bool(characteristics & IMAGE_FILE_32BIT_MACHINE),
          'IMVUClient.exe has IMAGE_FILE_32BIT_MACHINE')


def check_library(install):
    path = os.path.join(install, 'library.zip')
    try:
        archive = zipfile.ZipFile(path, 'r')
    except (IOError, OSError, zipfile.BadZipfile) as error:
        check(False, 'library.zip is unreadable: %s' % error)
        return
    try:
        names = set(archive.namelist())
        broken = archive.testzip()
        check(broken is None, 'library.zip has no corrupt entry%s'
              % ('' if broken is None else ' (%s)' % broken))
        for entry, marker in MODULES:
            if entry not in names:
                check(False, 'library.zip contains %s' % entry)
                continue
            check(marker in archive.read(entry),
                  '%s is the patched module (marker %r)' % (entry, marker))
    finally:
        archive.close()


def check_interface(install):
    path = os.path.join(install, 'ui', 'chrome', 'imvuContent.jar')
    try:
        archive = zipfile.ZipFile(path, 'r')
    except (IOError, OSError, zipfile.BadZipfile) as error:
        check(False, 'imvuContent.jar is unreadable: %s' % error)
        return
    try:
        names = set(archive.namelist())
        root = os.path.join(SOURCES, 'interface')
        for base, _dirs, files in os.walk(root):
            for name in sorted(files):
                source = os.path.join(base, name)
                entry = os.path.relpath(source, root).replace(os.sep, '/')
                if entry not in names:
                    check(False, 'imvuContent.jar contains %s' % entry)
                    continue
                with open(source, 'rb') as handle:
                    expected = handle.read()
                check(archive.read(entry) == expected,
                      '%s matches t5de/sources/interface' % entry)
        settings = archive.read('settings/SettingsController.js')
        for name in ('frameRateLimit', 'lowerBackgroundFps', 'showMemoryUsage', 'sendUsageData'):
            check(name in settings, 'settings page offers %s' % name)
        for name in ('MessageList', 'MissedChatList', 'GetMatchedList'):
            page = archive.read('inbox/%s.js' % name)
            check('purgeElement' in page and page.count('t5deTooltips') == 4, 'inbox/%s.js frees its old rows' % name)
    finally:
        archive.close()


def check_features():
    """Behaviour tests that do not need a running client."""
    import test_client_features
    try:
        test_client_features.main()
    except Exception:
        import traceback
        traceback.print_exc()
        check(False, 'scripts/test_client_features.py passes')


def check_runtime(install):
    path = os.path.join(install, '_t5de_kit', 'cache_policy.py')
    check(os.path.isfile(path), '_t5de_kit/cache_policy.py is installed as %s' % path)
    if os.path.isfile(path):
        data = open(path, 'rb').read()
        check(b'def plan(' in data and b'def prune(' in data,
              '_t5de_kit/cache_policy.py is the pruning helper')


def main(argv):
    install = argv[1] if len(argv) > 1 else os.path.join(ROOT, 'IMVUClient')
    if not os.path.isdir(install):
        print('no client directory at %s' % install)
        return 2

    print('checking %s' % install)
    check_executable(install)
    check_library(install)
    check_interface(install)
    check_runtime(install)
    check_features()

    if problems:
        print('\n%d problem(s) - not safe to package:' % len(problems))
        for problem in problems:
            print('  * %s' % problem)
        return 1
    print('\nbuild looks good')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
