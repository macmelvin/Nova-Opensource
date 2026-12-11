"""Windows Credential Manager, the Windows counterpart of the macOS Keychain.

Uses the system's own advapi32 library; nothing extra to install. Not yet run on Windows.
"""
import ctypes
from ctypes import POINTER, byref, c_char, c_uint32, c_void_p, c_wchar_p

GENERIC = 1
LOCAL_MACHINE = 2  # kept on this computer; never roams to another
MAX_BYTES = 2560   # Windows' own limit for one credential
NOT_FOUND = 1168


class FILETIME(ctypes.Structure):
    _fields_ = [("low", c_uint32), ("high", c_uint32)]


class CREDENTIAL(ctypes.Structure):
    _fields_ = [("Flags", c_uint32), ("Type", c_uint32), ("TargetName", c_wchar_p),
                ("Comment", c_wchar_p), ("LastWritten", FILETIME), ("CredentialBlobSize", c_uint32),
                ("CredentialBlob", POINTER(c_char)), ("Persist", c_uint32),
                ("AttributeCount", c_uint32), ("Attributes", c_void_p), ("TargetAlias", c_wchar_p),
                ("UserName", c_wchar_p)]


def _library():
    library = ctypes.WinDLL("advapi32", use_last_error=True)
    library.CredWriteW.argtypes = [POINTER(CREDENTIAL), c_uint32]
    library.CredReadW.argtypes = [c_wchar_p, c_uint32, c_uint32, POINTER(POINTER(CREDENTIAL))]
    library.CredDeleteW.argtypes = [c_wchar_p, c_uint32, c_uint32]
    library.CredFree.argtypes = [c_void_p]
    library.CredFree.restype = None
    return library


def _target(service, account):
    return "%s:%s" % (service, account)


def store(service, account, value, library=None):
    data = value.encode("utf-8")
    if not data or len(data) > MAX_BYTES:
        raise OSError("that is empty or too long to save")
    blob = ctypes.create_string_buffer(data, len(data))
    item = CREDENTIAL(Type=GENERIC, TargetName=_target(service, account), UserName=account,
                      CredentialBlobSize=len(data), Persist=LOCAL_MACHINE,
                      CredentialBlob=ctypes.cast(blob, POINTER(c_char)))
    if not (library or _library()).CredWriteW(byref(item), 0):
        raise OSError("Windows did not save it")


def read(service, account, library=None):
    """The saved value, or None."""
    library = library or _library()
    found = POINTER(CREDENTIAL)()
    if not library.CredReadW(_target(service, account), GENERIC, 0, byref(found)):
        return None
    try:
        item = found.contents
        return ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-8")
    finally:
        library.CredFree(found)


def delete(service, account, library=None):
    (library or _library()).CredDeleteW(_target(service, account), GENERIC, 0)
