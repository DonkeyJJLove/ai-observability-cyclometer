"""Scoped private state permissions, including real protected Windows DACLs.

Only the named newly created/empty directory is secured. No machine policy,
service identity, parent ACL or unrelated directory is modified. Windows uses
documented Win32 APIs through ctypes; no shell, account-name lookup or external
dependency is involved. Failure to establish/verify permissions is fatal.
"""

from __future__ import annotations

import os
from pathlib import Path
import stat


def _path(value: str | Path) -> Path:
    # Do not resolve a final symlink before checking it.
    result = Path(os.path.abspath(os.fspath(value)))
    if result.is_symlink():
        raise PermissionError("private state paths must not be symbolic links")
    return result


def secure_private_directory(value: str | Path) -> dict:
    """Create a private directory, or secure an existing empty owned directory."""
    path = _path(value)
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise PermissionError("only a new or empty directory may be secured")
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        return _WindowsSecurity().secure_directory(path)
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise PermissionError("private directory must be owned by the current user")
    os.chmod(path, 0o700)
    return verify_private_directory(path)


def verify_private_directory(value: str | Path) -> dict:
    path = _path(value)
    if os.name == "nt":
        return _WindowsSecurity().verify(path, directory=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise PermissionError("state directory must be owned by the current user and deny group/other access")
    return {"platform": "posix", "verified": True, "mode": format(stat.S_IMODE(info.st_mode), "04o")}


def verify_private_file(value: str | Path) -> dict:
    path = _path(value)
    if os.name == "nt":
        return _WindowsSecurity().verify(path, directory=False)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise PermissionError("credential file must be owned by the current user and deny group/other access")
    return {"platform": "posix", "verified": True, "mode": format(stat.S_IMODE(info.st_mode), "04o")}


class _WindowsSecurity:
    """Small Win32 binding loaded only on Windows.

    Directories receive a protected DACL with inheritable full-control ACEs for
    the current process user, LocalSystem and Builtin Administrators. File
    verification permits inheritance of precisely those principals. Explicit
    ACL verification rejects null ACLs, extra principals, reparse points,
    unsupported ACE types, missing grants and unavailable persistent ACLs.
    """

    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w
        self.c, self.w = c, w
        self.kernel = c.WinDLL("kernel32", use_last_error=True)
        self.adv = c.WinDLL("advapi32", use_last_error=True)
        pointer = c.c_void_p
        self.kernel.GetCurrentProcess.restype = w.HANDLE
        self.kernel.CloseHandle.argtypes = [w.HANDLE]
        self.kernel.CloseHandle.restype = w.BOOL
        self.kernel.LocalFree.argtypes = [pointer]
        self.kernel.LocalFree.restype = pointer
        self.kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, pointer, w.DWORD, w.DWORD, w.HANDLE]
        self.kernel.CreateFileW.restype = w.HANDLE
        self.kernel.CreateDirectoryW.argtypes = [w.LPCWSTR, pointer]
        self.kernel.CreateDirectoryW.restype = w.BOOL
        self.adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)]
        self.adv.OpenProcessToken.restype = w.BOOL
        self.adv.GetTokenInformation.argtypes = [w.HANDLE, c.c_int, pointer, w.DWORD, c.POINTER(w.DWORD)]
        self.adv.GetTokenInformation.restype = w.BOOL
        self.adv.ConvertSidToStringSidW.argtypes = [pointer, c.POINTER(pointer)]
        self.adv.ConvertSidToStringSidW.restype = w.BOOL
        self.adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, c.POINTER(pointer), c.POINTER(w.DWORD)]
        self.adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = w.BOOL
        self.adv.GetSecurityDescriptorDacl.argtypes = [pointer, c.POINTER(w.BOOL), c.POINTER(pointer), c.POINTER(w.BOOL)]
        self.adv.GetSecurityDescriptorDacl.restype = w.BOOL
        self.adv.GetSecurityDescriptorControl.argtypes = [pointer, c.POINTER(w.WORD), c.POINTER(w.DWORD)]
        self.adv.GetSecurityDescriptorControl.restype = w.BOOL
        self.adv.GetSecurityInfo.argtypes = [w.HANDLE, c.c_int, w.DWORD, c.POINTER(pointer), pointer, c.POINTER(pointer), pointer, c.POINTER(pointer)]
        self.adv.GetSecurityInfo.restype = w.DWORD
        self.adv.SetSecurityInfo.argtypes = [w.HANDLE, c.c_int, w.DWORD, pointer, pointer, pointer, pointer]
        self.adv.SetSecurityInfo.restype = w.DWORD
        self.adv.GetAclInformation.argtypes = [pointer, pointer, w.DWORD, c.c_int]
        self.adv.GetAclInformation.restype = w.BOOL
        self.adv.GetAce.argtypes = [pointer, w.DWORD, c.POINTER(pointer)]
        self.adv.GetAce.restype = w.BOOL

        class FileInfo(c.Structure):
            _fields_ = [("attributes", w.DWORD), ("creation", w.FILETIME), ("access", w.FILETIME),
                        ("write", w.FILETIME), ("volume", w.DWORD), ("size_high", w.DWORD),
                        ("size_low", w.DWORD), ("links", w.DWORD), ("index_high", w.DWORD), ("index_low", w.DWORD)]

        class SecurityAttributes(c.Structure):
            _fields_ = [("length", w.DWORD), ("descriptor", pointer), ("inherit_handle", w.BOOL)]

        class AclInfo(c.Structure):
            _fields_ = [("count", w.DWORD), ("used", w.DWORD), ("free", w.DWORD)]

        self.FileInfo, self.SecurityAttributes, self.AclInfo = FileInfo, SecurityAttributes, AclInfo
        self.kernel.GetFileInformationByHandle.argtypes = [w.HANDLE, c.POINTER(FileInfo)]
        self.kernel.GetFileInformationByHandle.restype = w.BOOL
        self.user_sid = self._current_user_sid()
        self.allowed = {self.user_sid, "S-1-5-18", "S-1-5-32-544"}

    def _error(self, message: str, code: int | None = None):
        error = self.c.get_last_error() if code is None else code
        raise PermissionError(error, message)

    def _sid_string(self, sid) -> str:
        output = self.c.c_void_p()
        if not sid or not self.adv.ConvertSidToStringSidW(sid, self.c.byref(output)):
            self._error("cannot inspect Windows security principal")
        try:
            return self.c.wstring_at(output.value)
        finally:
            self.kernel.LocalFree(output)

    def _current_user_sid(self) -> str:
        c, w = self.c, self.w
        token = w.HANDLE()
        if not self.adv.OpenProcessToken(self.kernel.GetCurrentProcess(), 0x0008, c.byref(token)):
            self._error("cannot query current Windows process identity")
        try:
            size = w.DWORD()
            self.adv.GetTokenInformation(token, 1, None, 0, c.byref(size))
            if not 1 <= size.value <= 65_536:
                self._error("invalid Windows token size")
            buffer = c.create_string_buffer(size.value)
            if not self.adv.GetTokenInformation(token, 1, buffer, size.value, c.byref(size)):
                self._error("cannot read current Windows process identity")
            sid = c.cast(buffer, c.POINTER(c.c_void_p)).contents.value
            return self._sid_string(sid)
        finally:
            self.kernel.CloseHandle(token)

    def _open(self, path: Path, *, writing: bool = False):
        # Open the final object itself, with no share-delete, so a junction or
        # path replacement cannot redirect the ACL operation to another object.
        access = 0x00020000 | (0x00040000 if writing else 0)
        handle = self.kernel.CreateFileW(str(path), access, 0x00000001 | 0x00000002,
                                          None, 3, 0x02000000 | 0x00200000, None)
        if handle == self.c.c_void_p(-1).value:
            self._error("cannot open private Windows state object")
        return handle

    def _inspect_handle(self, handle, *, directory: bool) -> dict:
        c, w = self.c, self.w
        info = self.FileInfo()
        if not self.kernel.GetFileInformationByHandle(handle, c.byref(info)):
            self._error("cannot inspect private Windows state object")
        if info.attributes & 0x400 or bool(info.attributes & 0x10) != directory:
            raise PermissionError("private Windows state must be the expected regular object, never a reparse point")
        owner, dacl, descriptor = c.c_void_p(), c.c_void_p(), c.c_void_p()
        status = self.adv.GetSecurityInfo(handle, 1, 0x00000001 | 0x00000004,
                                          c.byref(owner), None, c.byref(dacl), None, c.byref(descriptor))
        if status:
            self._error("cannot inspect Windows state ACL", status)
        try:
            if not dacl.value:
                raise PermissionError("private Windows state must not have a null DACL")
            owner_sid = self._sid_string(owner)
            if owner_sid not in self.allowed or directory and owner_sid != self.user_sid:
                raise PermissionError("private Windows state owner is not the expected local identity")
            control, revision = w.WORD(), w.DWORD()
            if not self.adv.GetSecurityDescriptorControl(descriptor, c.byref(control), c.byref(revision)):
                self._error("cannot inspect Windows DACL protection")
            if directory and not control.value & 0x1000:
                raise PermissionError("private Windows directory DACL must be protected from parent inheritance")
            acl_info = self.AclInfo()
            if not self.adv.GetAclInformation(dacl, c.byref(acl_info), c.sizeof(acl_info), 2):
                self._error("cannot inspect Windows DACL entries")
            if not 1 <= acl_info.count <= 8:
                raise PermissionError("unexpected Windows private DACL entry count")
            principals = set()
            for index in range(acl_info.count):
                ace = c.c_void_p()
                if not self.adv.GetAce(dacl, index, c.byref(ace)):
                    self._error("cannot inspect Windows private DACL entry")
                header = c.string_at(ace.value, 4)
                ace_type, flags = header[0], header[1]
                size = int.from_bytes(header[2:4], "little")
                if ace_type != 0 or size < 12 or flags & 0x08:
                    raise PermissionError("unexpected Windows private DACL entry type")
                if directory and flags != 0x03:
                    raise PermissionError("private directory grants must inherit only to its files and directories")
                mask = c.cast(ace.value + 4, c.POINTER(w.DWORD)).contents.value
                principal = self._sid_string(ace.value + 8)
                if principal not in self.allowed or mask != 0x001F01FF:
                    raise PermissionError("Windows state DACL grants access outside the private principal policy")
                principals.add(principal)
            if principals != self.allowed:
                raise PermissionError("Windows state DACL is missing a required private principal")
            return {"platform": "windows", "verified": True, "protected_dacl": bool(control.value & 0x1000),
                    "principal_policy": "current-user-system-administrators"}
        finally:
            self.kernel.LocalFree(descriptor)

    def secure_directory(self, path: Path) -> dict:
        c, w = self.c, self.w
        descriptor = c.c_void_p()
        sddl = "O:" + self.user_sid + "D:P" + "".join("(A;OICI;FA;;;" + sid + ")" for sid in sorted(self.allowed))
        if not self.adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, c.byref(descriptor), None):
            self._error("cannot construct private Windows DACL")
        try:
            attributes = self.SecurityAttributes(c.sizeof(self.SecurityAttributes), descriptor, False)
            if not self.kernel.CreateDirectoryW(str(path), c.byref(attributes)) and c.get_last_error() != 183:
                self._error("cannot create private Windows directory")
            handle = self._open(path, writing=True)
            try:
                # Owner verification precedes any change to an existing object.
                owner, existing_descriptor = c.c_void_p(), c.c_void_p()
                status = self.adv.GetSecurityInfo(handle, 1, 1, c.byref(owner), None, None, None, c.byref(existing_descriptor))
                if status:
                    self._error("cannot verify Windows directory owner", status)
                try:
                    if self._sid_string(owner) != self.user_sid:
                        raise PermissionError("refusing to alter a Windows directory owned by another identity")
                finally:
                    self.kernel.LocalFree(existing_descriptor)
                info = self.FileInfo()
                if not self.kernel.GetFileInformationByHandle(handle, c.byref(info)) or info.attributes & 0x400 or not info.attributes & 0x10:
                    raise PermissionError("refusing to alter a reparse point or non-directory")
                present, defaulted, dacl = w.BOOL(), w.BOOL(), c.c_void_p()
                if not self.adv.GetSecurityDescriptorDacl(descriptor, c.byref(present), c.byref(dacl), c.byref(defaulted)) or not present or not dacl:
                    self._error("private Windows DACL construction failed")
                status = self.adv.SetSecurityInfo(handle, 1, 0x00000004 | 0x80000000, None, None, dacl, None)
                if status:
                    self._error("cannot apply protected Windows state DACL", status)
                return self._inspect_handle(handle, directory=True)
            finally:
                self.kernel.CloseHandle(handle)
        finally:
            self.kernel.LocalFree(descriptor)

    def verify(self, path: Path, *, directory: bool) -> dict:
        handle = self._open(path)
        try:
            return self._inspect_handle(handle, directory=directory)
        finally:
            self.kernel.CloseHandle(handle)
