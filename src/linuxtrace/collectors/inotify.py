"""Minimal ctypes inotify watcher (no third-party dependency).

Watches only the parent directories of the whitelisted config and static files
and filters events to the exact filenames.  inotify is only a trigger; stable
content/metadata snapshots remain the source of truth for change versions.
"""
from __future__ import annotations

import ctypes
import os
import struct
from typing import Any

IN_MODIFY = 0x00000002
IN_ATTRIB = 0x00000004
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800
IN_IGNORED = 0x00008000
IN_NONBLOCK = 0o4000
IN_CLOEXEC = 0o2000000

_MASK = IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE
_EVENT_HEADER = struct.Struct("iIII")
_EVENT_NAMES = {
    IN_MODIFY: "modify", IN_ATTRIB: "attrib", IN_CLOSE_WRITE: "close_write", IN_MOVED_FROM: "moved_from",
    IN_MOVED_TO: "moved_to", IN_CREATE: "create", IN_DELETE: "delete", IN_DELETE_SELF: "delete_self",
    IN_MOVE_SELF: "move_self", IN_IGNORED: "ignored",
}


def _decode_mask(mask: int) -> list[str]:
    return [name for bit, name in _EVENT_NAMES.items() if mask & bit]


class InotifyWatcher:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = -1
        self.watches: dict[int, dict] = {}
        self.available = False
        self.error = ""
        try:
            init = self.libc.inotify_init1
            init.argtypes = [ctypes.c_int]; init.restype = ctypes.c_int
            fd = init(IN_NONBLOCK | IN_CLOEXEC)
            if fd < 0:
                raise OSError(ctypes.get_errno(), "inotify_init1 failed")
            self.fd = fd
            add = self.libc.inotify_add_watch
            add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]; add.restype = ctypes.c_int
            roles = {
                "config": (cfg["paths"]["config_file"],),
                "static": (cfg["paths"]["static_file"],),
            }
            for role, (path,) in roles.items():
                directory = os.path.dirname(path)
                name = os.path.basename(path)
                if not os.path.isdir(directory):
                    continue
                wd = add(self.fd, directory.encode("utf-8"), _MASK)
                if wd < 0:
                    continue
                existing = self.watches.get(wd)
                if existing:
                    existing["names"].add(name); existing["roles"].add(role); existing["paths"][role] = path
                else:
                    self.watches[wd] = {"dir": directory, "names": {name}, "roles": {role}, "paths": {role: path}}
            self.available = bool(self.watches)
            if not self.available:
                self.error = "no_watch_available"
        except Exception as exc:  # pragma: no cover - defensive
            self.error = f"{type(exc).__name__}: {exc}"
            self.close()

    def poll(self) -> list[dict]:
        """Drain pending inotify events; return relevant whitelist events only."""
        if self.fd < 0:
            return []
        out: list[dict] = []
        while True:
            try:
                buf = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            except OSError:
                break
            if not buf:
                break
            off = 0
            while off + _EVENT_HEADER.size <= len(buf):
                wd, mask, cookie, length = _EVENT_HEADER.unpack_from(buf, off)
                off += _EVENT_HEADER.size
                raw_name = buf[off:off + length].split(b"\x00", 1)[0]
                off += length
                name = raw_name.decode("utf-8", "replace")
                w = self.watches.get(wd)
                if not w:
                    continue
                self_event = bool(mask & (IN_DELETE_SELF | IN_MOVE_SELF))
                if name and name not in w["names"] and not self_event:
                    continue
                out.append({"wd": wd, "dir": w["dir"], "name": name, "mask": mask,
                            "names": _decode_mask(mask), "cookie": cookie,
                            "roles": sorted(w["roles"])})
        return out

    def close(self) -> None:
        if self.fd >= 0:
            try: os.close(self.fd)
            except OSError: pass
            self.fd = -1
        self.watches = {}

    def __del__(self):
        try: self.close()
        except Exception: pass
