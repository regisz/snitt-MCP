"""Check on Windows that only the current user can open a file (stdlib ``ctypes``).

``os.stat`` reports mode ``0666`` for every writable file on Windows, so the POSIX
``0600`` check cannot work there. The file's access control list (ACL) is read instead.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path

# SYSTEM, Administrators (like root on POSIX) and OWNER RIGHTS (the file's owner).
_TRUSTED_SIDS = frozenset({"S-1-5-18", "S-1-5-32-544", "S-1-3-4"})

_SE_FILE_OBJECT = 1
_DACL_SECURITY_INFORMATION = 0x4
_TOKEN_QUERY = 0x8
_TOKEN_USER = 1
_ACCESS_ALLOWED_ACE = 0
_ACCESS_DENIED_ACE = 1
_INHERIT_ONLY_ACE = 0x8


class _Acl(ctypes.Structure):
    _fields_ = [
        ("AclRevision", ctypes.c_ubyte),
        ("Sbz1", ctypes.c_ubyte),
        ("AclSize", ctypes.c_ushort),
        ("AceCount", ctypes.c_ushort),
        ("Sbz2", ctypes.c_ushort),
    ]


class _AccessAce(ctypes.Structure):
    """``ACCESS_ALLOWED_ACE``; the SID starts at ``SidStart``."""

    _fields_ = [
        ("AceType", ctypes.c_ubyte),
        ("AceFlags", ctypes.c_ubyte),
        ("AceSize", ctypes.c_ushort),
        ("Mask", wintypes.DWORD),
        ("SidStart", wintypes.DWORD),
    ]


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


def _libraries() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    """Return ``advapi32`` and ``kernel32`` with the used signatures declared."""
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer_out = ctypes.POINTER(ctypes.c_void_p)
    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, pointer_out, pointer_out, pointer_out, pointer_out, pointer_out,
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, pointer_out]
    advapi32.GetAce.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, pointer_out]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return advapi32, kernel32


def _sid_text(advapi32: ctypes.WinDLL, kernel32: ctypes.WinDLL, sid: int) -> str:
    text = ctypes.c_void_p()
    if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.wstring_at(text.value)
    finally:
        kernel32.LocalFree(text)


def _current_user_sid(advapi32: ctypes.WinDLL, kernel32: ctypes.WinDLL) -> str:
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD()
        advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(token, _TOKEN_USER, buffer, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return _sid_text(advapi32, kernel32, _SidAndAttributes.from_buffer(buffer).Sid)
    finally:
        kernel32.CloseHandle(token)


def is_private_file(path: Path) -> bool:
    """Return whether only the current user, SYSTEM and Administrators have access.

    A missing ACL (everyone has access) and unknown entry types count as not private.

    :param Path path: Existing file.
    :rtype: bool
    :raises OSError: If the ACL cannot be read.
    """
    advapi32, kernel32 = _libraries()
    trusted = _TRUSTED_SIDS | {_current_user_sid(advapi32, kernel32)}
    dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    error = advapi32.GetNamedSecurityInfoW(
        str(path), _SE_FILE_OBJECT, _DACL_SECURITY_INFORMATION, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor)
    )
    if error:
        raise ctypes.WinError(error)
    try:
        if not dacl.value:
            return False
        for index in range(_Acl.from_address(dacl.value).AceCount):
            address = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(address)):
                raise ctypes.WinError(ctypes.get_last_error())
            ace = _AccessAce.from_address(address.value)
            if ace.AceType == _ACCESS_DENIED_ACE or ace.AceFlags & _INHERIT_ONLY_ACE:
                continue
            if ace.AceType != _ACCESS_ALLOWED_ACE:
                return False
            if _sid_text(advapi32, kernel32, address.value + _AccessAce.SidStart.offset) not in trusted:
                return False
        return True
    finally:
        kernel32.LocalFree(descriptor)
