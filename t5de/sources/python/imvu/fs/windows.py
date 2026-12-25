# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: D:\a\t5de\t5de\library\imvu\fs\windows.py
# Compiled at: 2026-12-07 21:13:05
r"""T5DE: keep the client's extracted-texture cache out of Temporary Internet Files.

Original (decompiled, 554.8):

    def getCacheDirectory():
        from win32com.shell import shellcon
        return getSpecialDirectory(shellcon.CSIDL_INET_CACHE)

`imvu.cfl.AssetCache` keeps every extracted texture in `<cacheDirectory>/assets`, and
`imvu.fs.getCacheFileSystem()` is exactly that directory. CSIDL_INET_CACHE is
`%LOCALAPPDATA%\Microsoft\Windows\INetCache` - the browser cache - so three different
things delete the client's textures behind its back:

* Storage Sense with "delete temporary files that apps aren't using";
* Disk Cleanup / "clear browsing data";
* the per-user Internet cache limit (`CacheLimit`, 330 MB here), which is below what a
  dress-up session needs.

The client's own budget for the same folder is smaller than one outfit anyway; see
`ChatGateway.tune_asset_cache()` for that half.

This version puts the folder next to the rest of the user's IMVU state instead, and falls
back to the original location if it cannot be created. Everything else is unchanged.
"""
import sys, os, win32con, win32api, win32file, pywintypes
from . import READ
T5DE_MARKER = 't5de: private asset cache'
MemoryMapError = WindowsError if sys.version.startswith('2.6') else ValueError
FILE_APPEND_DATA = 4

def getSpecialDirectory(csidl, relative='.', getFolderPath=None):
    from win32com.shell import shell
    getFolderPath = getFolderPath or shell.SHGetFolderPath
    special = getFolderPath(0, csidl, 0, 0)
    dir = os.path.join(special, relative)
    if not os.path.isdir(dir):
        os.makedirs(dir)
    return dir


def getCacheDirectory():
    r"""t5de: %APPDATA%\IMVU\AssetCache instead of the Internet cache."""
    from win32com.shell import shellcon
    try:
        return getSpecialDirectory(shellcon.CSIDL_APPDATA, os.path.join('IMVU', 'AssetCache'))
    except Exception:
        return getSpecialDirectory(shellcon.CSIDL_INTERNET_CACHE)


def getUserDirectory():
    from win32com.shell import shellcon
    return getSpecialDirectory(shellcon.CSIDL_APPDATA, 'IMVU')


def getCreateModeProjectDirectory():
    from win32com.shell import shellcon
    return getSpecialDirectory(shellcon.CSIDL_PERSONAL, 'IMVU Projects')


def getDesktopDirectory():
    from win32com.shell import shellcon
    return getSpecialDirectory(shellcon.CSIDL_DESKTOPDIRECTORY)


def openFile(path, mode, share):
    ret = None
    if share not in (None, READ):
        raise AssertionError('Unknown share mode', share)
    desiredAccess = 0
    desiredAccess |= win32con.GENERIC_READ if 'r' in mode else 0
    desiredAccess |= win32con.GENERIC_WRITE if 'w' in mode else 0
    desiredAccess |= FILE_APPEND_DATA if 'a' in mode else 0
    if share is READ:
        shareMode = win32con.FILE_SHARE_READ
    else:
        shareMode = win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE
    if 'w' in mode:
        cd = win32con.CREATE_ALWAYS
    else:
        cd = win32con.OPEN_EXISTING
    try:
        file_handle = win32file.CreateFileW(path, desiredAccess, shareMode, None, cd, win32con.FILE_ATTRIBUTE_NORMAL, None)
    except pywintypes.error as e:
        raise IOError(e)

    ret = None
    osfh = file_handle.Detach()
    fd = win32file._open_osfhandle(osfh, 0)
    ret = os.fdopen(fd, mode)
    file_handle.close()
    return ret


def watchdir(path):
    from windows_dir_watcher import DirectoryWatcher
    return DirectoryWatcher(path)


def getActualCaseOfFile(file):
    return win32api.GetLongPathName(win32api.GetShortPathName(file))


def getUntrackedHandle(fileSystem, filename):
    return win32file.CreateFile(fileSystem.getRealFileSystemPath(filename), win32file.GENERIC_READ, win32file.FILE_SHARE_READ | win32file.FILE_SHARE_WRITE, None, win32file.OPEN_EXISTING, 0, 0)