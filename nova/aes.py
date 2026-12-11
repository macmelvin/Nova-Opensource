"""AES-256-CBC from a library already on the computer. Nothing extra to install.

macOS uses CommonCrypto. Windows and Linux use OpenSSL's libcrypto, which Python itself
ships with on Windows. Both give identical bytes, so a backup made on one opens on the other.
"""
import ctypes
import ctypes.util
import glob
import os
import sys


class AESError(Exception):
    pass


def common_crypto(decrypt, key, iv, data):
    lib = ctypes.CDLL("/usr/lib/libSystem.dylib")
    crypt = lib.CCCrypt
    crypt.restype = ctypes.c_int32
    crypt.argtypes = [ctypes.c_uint32] * 3 + [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    out = ctypes.create_string_buffer(len(data) + 16)
    moved = ctypes.c_size_t(0)
    status = crypt(1 if decrypt else 0, 0, 1, key, len(key), iv, data, len(data),
                   out, len(out), ctypes.byref(moved))
    if status:
        raise AESError("Encryption failed (%d)." % status)
    return out.raw[:moved.value]


def find_libcrypto():
    if os.name == "nt":
        found = glob.glob(os.path.join(sys.base_prefix, "DLLs", "libcrypto*.dll"))
        return found[0] if found else ctypes.util.find_library("libcrypto")
    return ctypes.util.find_library("crypto")


def openssl_crypto(decrypt, key, iv, data, path=None):
    path = path or find_libcrypto()
    if not path:
        raise AESError("No encryption library was found on this computer.")
    lib = ctypes.CDLL(path)
    pointer, integer = ctypes.c_void_p, ctypes.c_int
    lib.EVP_CIPHER_CTX_new.restype = pointer
    lib.EVP_aes_256_cbc.restype = pointer
    lib.EVP_CIPHER_CTX_free.argtypes = [pointer]
    lib.EVP_CipherInit_ex.argtypes = [pointer, pointer, pointer, ctypes.c_char_p, ctypes.c_char_p, integer]
    lib.EVP_CipherUpdate.argtypes = [pointer, pointer, ctypes.POINTER(integer), ctypes.c_char_p, integer]
    lib.EVP_CipherFinal_ex.argtypes = [pointer, pointer, ctypes.POINTER(integer)]
    context = lib.EVP_CIPHER_CTX_new()
    try:
        out = ctypes.create_string_buffer(len(data) + 32)
        first, last = integer(0), integer(0)
        ok = (lib.EVP_CipherInit_ex(context, lib.EVP_aes_256_cbc(), None, key, iv, 0 if decrypt else 1)
              and lib.EVP_CipherUpdate(context, out, ctypes.byref(first), data, len(data))
              and lib.EVP_CipherFinal_ex(context, ctypes.byref(out, first.value), ctypes.byref(last)))
        if not ok:
            raise AESError("Encryption failed.")
        return out.raw[:first.value + last.value]
    finally:
        lib.EVP_CIPHER_CTX_free(context)


def cbc(decrypt, key, iv, data):
    return (common_crypto if sys.platform == "darwin" else openssl_crypto)(decrypt, key, iv, data)
