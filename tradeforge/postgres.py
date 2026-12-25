"""Local TradeForge PostgreSQL profile. Never fail over to a second writer."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess

PORT = 55432
VERSION = 1
MARK = b"TradeForge PostgreSQL 1\n"


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _bind_dpapi():
    crypt = ctypes.windll.crypt32
    kernel = ctypes.windll.kernel32
    blob_ptr = ctypes.POINTER(_Blob)
    crypt.CryptProtectData.argtypes = [
        blob_ptr,
        wintypes.LPCWSTR,
        blob_ptr,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        blob_ptr,
    ]
    crypt.CryptProtectData.restype = wintypes.BOOL
    crypt.CryptUnprotectData.argtypes = [
        blob_ptr,
        ctypes.POINTER(wintypes.LPWSTR),
        blob_ptr,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        blob_ptr,
    ]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    return crypt, kernel


def protect(data, decrypt=False):
    # Windows DPAPI, current-user scope. Do not include secrets in argv or logs.
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.addressof(buf))
    dst = _Blob()
    api, kernel = _bind_dpapi()
    call = api.CryptUnprotectData if decrypt else api.CryptProtectData
    try:
        if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
            raise ctypes.WinError()
        if not dst.data:
            if dst.size:
                raise OSError("Windows DPAPI returned an invalid buffer")
            return b""
        return ctypes.string_at(dst.data, dst.size)
    finally:
        if dst.data:
            if dst.size:
                ctypes.memset(dst.data, 0, dst.size)
            kernel.LocalFree(dst.data)
        if not decrypt and len(data):
            ctypes.memset(buf, 0, len(data))


def vault():
    return Path(os.environ["LOCALAPPDATA"]) / "TradeForge" / "Postgres"


def settings(role="app"):
    return json.loads(protect((vault() / (role + ".bin")).read_bytes(), True))


def active(path, schema):
    """Match only explicitly migrated paths, never test or backup databases."""
    path = Path(path).resolve()
    if os.name != "nt":
        return False
    return bound_store(path, schema, vault())


def bound_store(path, schema, folder):
    binding = folder / "active.json"
    pending = binding.with_suffix(".pending")
    if pending.is_file() and Path(json.loads(pending.read_bytes())[schema]) == path:
        raise RuntimeError("PostgreSQL cutover incomplete. Keep writers paused.")
    if binding.is_file():
        paths = json.loads(binding.read_bytes())
        if Path(paths[schema]) == path:
            if not path.is_file() or path.stat().st_size != len(MARK) or path.read_bytes() != MARK:
                raise RuntimeError("PostgreSQL store marker missing or changed")
            return True
    if path.is_file():
        with path.open("rb") as f:
            if f.read(len(MARK)) == MARK:
                raise RuntimeError("PostgreSQL profile missing. Restore the local binding before use.")
    return False


def open_pg(schema, role="app", *, database=None):
    import psycopg
    from psycopg import sql
    cfg = settings(role)
    db = psycopg.connect(host="127.0.0.1", port=PORT, dbname=database or cfg["database"],
                         user="tf_" + role, password=cfg["password"], connect_timeout=4,
                         sslmode="disable", application_name="TradeForge", autocommit=True)
    try:
        if role != "migration":
            info = db.execute("SELECT instance,version FROM control.identity").fetchone()
            if info != (cfg["instance"], VERSION):
                raise RuntimeError("Wrong TradeForge database or schema version")
        db.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
        db.execute("SET lock_timeout = '10s'")
        return db
    except BaseException:
        db.close()
        raise


def wake():
    subprocess.run(["wsl.exe", "-d", "TradeForge", "-u", "root", "--exec",
                    "systemctl", "start", "postgresql@16-main"], check=True, timeout=45,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    subprocess.run(["wsl.exe", "-d", "TradeForge", "-u", "postgres", "--exec",
                    "pg_isready", "-p", str(PORT), "-d", "postgres"], check=True, timeout=12,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    with open_pg("research") as db:
        db.execute("SELECT 1 FROM trades LIMIT 1")
