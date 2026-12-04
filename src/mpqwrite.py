# Writes a modified copy of an MPQ archive (replay or map): files put in, replaced or deleted. Replaces MPQ Editor
# for the three things the converter does (add CameraData.xml to a map, replace replay.details, drop
# replay.sync.events), using StormLib (vendor/StormLib.dll, MIT, Ladislav Zezula) - the library MPQ Editor is built
# on, so the result is what the game already accepted from MPQ Editor: same archive format, "(listfile)" and
# "(attributes)" kept up to date, and the archive compacted after a delete.
# A hand-written format-1 writer was tried first: the game opened a byte-for-byte rewrite but refused every copy with
# any file changed, whether new files were stored plain, bzip2 or zlib.
import ctypes, pathlib, shutil
from ctypes import wintypes as W

DLL = pathlib.Path(__file__).parent / "vendor" / "StormLib.dll"
FILE_COMPRESS, FILE_REPLACE = 0x00000200, 0x80000000
ZLIB = 0x02
_lib = None


def _dll():
    global _lib
    if _lib is None:
        d = ctypes.WinDLL(str(DLL), use_last_error=True)
        H, PH = ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        for name, args in {
            "SFileOpenArchive": [ctypes.c_wchar_p, W.DWORD, W.DWORD, PH],   # Unicode build: wide paths
            "SFileCloseArchive": [H],
            "SFileGetMaxFileCount": [H],
            "SFileSetMaxFileCount": [H, W.DWORD],
            "SFileHasFile": [H, ctypes.c_char_p],
            "SFileRemoveFile": [H, ctypes.c_char_p, W.DWORD],
            "SFileCreateFile": [H, ctypes.c_char_p, ctypes.c_ulonglong, W.DWORD, W.DWORD, W.DWORD, PH],
            "SFileWriteFile": [H, ctypes.c_char_p, W.DWORD, W.DWORD],
            "SFileFinishFile": [H],
            "SFileCompactArchive": [H, ctypes.c_char_p, W.BOOL],
        }.items():
            f = getattr(d, name)
            f.argtypes, f.restype = args, (W.DWORD if name == "SFileGetMaxFileCount" else W.BOOL)
        _lib = d
    return _lib


def _check(ok, what):
    if not ok:
        raise OSError(f"StormLib {what} failed (error {ctypes.get_last_error()})")


def rewrite(src, dst, put=None, delete=()):
    """Copy src to dst with put {name: bytes} added or replaced and delete [names] removed."""
    put = dict(put or {})
    d = _dll()
    shutil.copyfile(src, dst)
    h = ctypes.c_void_p()
    _check(d.SFileOpenArchive(str(dst), 0, 0, ctypes.byref(h)), f"open {dst}")
    try:
        added = [n for n in put if not d.SFileHasFile(h, n.encode())]
        if added:   # room for the new files (the hash table can be full); replacing needs none
            _check(d.SFileSetMaxFileCount(h, d.SFileGetMaxFileCount(h) + len(added) + 16), "set max file count")
        removed = False
        for name in delete:
            removed |= bool(d.SFileRemoveFile(h, name.encode(), 0))
        for name, data in put.items():
            f = ctypes.c_void_p()
            _check(d.SFileCreateFile(h, name.encode(), 0, len(data), 0, FILE_COMPRESS | FILE_REPLACE,
                                     ctypes.byref(f)), f"create {name}")
            _check(d.SFileWriteFile(f, data, len(data), ZLIB), f"write {name}")
            _check(d.SFileFinishFile(f), f"finish {name}")
        if removed:
            _check(d.SFileCompactArchive(h, None, False), "compact")
    finally:
        d.SFileCloseArchive(h)
