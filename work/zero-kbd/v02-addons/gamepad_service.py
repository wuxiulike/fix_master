#!/usr/bin/python3
"""Zero local USB HID Gamepad service (/dev/hidg3 -> /run/zero-gamepad.sock)."""
from __future__ import annotations

import argparse
import errno
import grp
import json
import logging
import os
import signal
import socket
import stat
import struct
import time

NEUTRAL = bytes(12)


def pack_report(buttons: int, lx: int, ly: int, rx: int, ry: int) -> bytes:
    b = int(buttons) & 0x1FFFF
    b0, b1, b2 = b & 0xFF, (b >> 8) & 0xFF, (b >> 16) & 0x01
    clamp = lambda v: max(-32767, min(32767, int(v)))
    return struct.pack("<BBBhhhhB", b0, b1, b2, clamp(lx), clamp(ly), clamp(rx), clamp(ry), 0)


def write_report(path: str, report: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    try:
        for attempt in range(5):
            try:
                n = os.write(fd, report)
                if n == len(report):
                    return
                raise OSError(f"gamepad HID partial write {n}/{len(report)}")
            except BlockingIOError as e:
                if e.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
                if attempt < 4:
                    time.sleep(0.008)
        raise BlockingIOError(errno.EAGAIN, "gamepad HID write retries exhausted")
    finally:
        os.close(fd)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default="/run/zero-gamepad.sock")
    ap.add_argument("--device", default="/dev/hidg3")
    ap.add_argument("--group", default="pi")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if not os.path.exists(args.device):
        raise RuntimeError(f"HID device not found: {args.device}")
    if os.path.exists(args.socket):
        if not stat.S_ISSOCK(os.stat(args.socket).st_mode):
            raise RuntimeError(f"Socket path is not a socket: {args.socket}")
        os.unlink(args.socket)

    stop = False

    def on_sig(*_):
        nonlocal stop
        stop = True

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, on_sig)

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(args.socket)
    gid = grp.getgrnam(args.group).gr_gid
    os.chown(args.socket, 0, gid)
    os.chmod(args.socket, 0o660)
    srv.listen(16)
    srv.settimeout(0.5)
    logging.info("listening on %s -> %s", args.socket, args.device)

    try:
        while not stop:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(2.0)
                data = bytearray()
                try:
                    while b"\n" not in data and len(data) < 4096:
                        ch = conn.recv(1024)
                        if not ch:
                            break
                        data.extend(ch)
                    req = json.loads(bytes(data).split(b"\n", 1)[0].decode("utf-8"))
                    cmd = req.get("command")
                    if cmd == "status":
                        resp = {"ok": True, "result": {"device": args.device}}
                    elif cmd == "release_all":
                        write_report(args.device, NEUTRAL)
                        resp = {"ok": True}
                    elif cmd == "state":
                        rep = pack_report(
                            req.get("buttons", 0), req.get("lx", 0), req.get("ly", 0),
                            req.get("rx", 0), req.get("ry", 0),
                        )
                        write_report(args.device, rep)
                        resp = {"ok": True}
                    else:
                        resp = {"ok": False, "error": f"unknown command: {cmd}"}
                except Exception as e:
                    resp = {"ok": False, "error": str(e)}
                try:
                    conn.sendall(json.dumps(resp, ensure_ascii=False).encode("utf-8") + b"\n")
                except OSError:
                    pass
    finally:
        try:
            write_report(args.device, NEUTRAL)
        except OSError:
            pass
        srv.close()
        if os.path.exists(args.socket):
            os.unlink(args.socket)


if __name__ == "__main__":
    main()
