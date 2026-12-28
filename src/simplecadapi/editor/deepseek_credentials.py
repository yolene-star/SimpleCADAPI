"""Opt-in Windows credential for SimpleCAD's direct DeepSeek connection.

Run this file directly with Python -I -S to enroll or replace the key.
"""

import ctypes
import getpass
import sys
from ctypes import wintypes

TARGET = "SimpleCAD/api.deepseek.com"
_GENERIC = 1
_LOCAL_MACHINE = 2  # Persist across logons of this user on this computer.
_NOT_FOUND = 1168
_NO_LOGON_SESSION = 1312


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def load(base):
    """Only send this credential to the two supported official base URLs."""
    if sys.platform != "win32" or base not in (
        "https://api.deepseek.com",
        "https://api.deepseek.com/v1",
    ):
        return None
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.POINTER(_Credential)()
    api.CredReadW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(type(pointer)),
    ]
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    if not api.CredReadW(TARGET, _GENERIC, 0, ctypes.byref(pointer)):
        code = ctypes.get_last_error()
        if code in (_NOT_FOUND, _NO_LOGON_SESSION):
            return None
        raise ctypes.WinError(code)
    try:
        item = pointer.contents
        raw = ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize)
        return raw.decode("utf-16-le")
    except UnicodeError:
        raise ValueError("Replace the invalid SimpleCAD DeepSeek credential") from None
    finally:
        api.CredFree(pointer)


def _save(key):
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("Invalid API key")
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
    blob = ctypes.create_string_buffer(key.encode("utf-16-le"))
    item = _Credential(
        Type=_GENERIC,
        TargetName=TARGET,
        UserName="SimpleCAD",
        CredentialBlobSize=ctypes.sizeof(blob) - 1,
        CredentialBlob=ctypes.addressof(blob),
        Persist=_LOCAL_MACHINE,
    )
    try:
        if not api.CredWriteW(ctypes.byref(item), 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        ctypes.memset(blob, 0, ctypes.sizeof(blob))


def _enroll():
    if sys.platform != "win32" or not sys.stdin.isatty() or len(sys.argv) != 1:
        raise SystemExit("Run in an interactive Windows terminal without arguments.")
    print("SimpleCAD | Windows Credential Manager | api.deepseek.com")
    print("仅保存在当前 Windows 用户的本机凭据中。按 Ctrl+C 取消。")
    while True:
        key = getpass.getpass(
            "请粘贴 DeepSeek API Key（输入不显示），然后按回车："
        ).strip()
        try:
            _save(key)
            break
        except ValueError:
            print("输入为空或含有无效字符，请重新输入。")
    if load("https://api.deepseek.com") != key:
        raise SystemExit("Credential read-back failed.")
    print("已保存并回读验证。未发送网络请求。")


if __name__ == "__main__":
    _enroll()
