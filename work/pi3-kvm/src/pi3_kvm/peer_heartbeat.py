from __future__ import annotations

import logging
import os
import socket
import subprocess
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

from .zero_client import ZeroClient, ZeroClientError


INTERVAL_SECONDS = 5.0
PROBE_TIMEOUT_SECONDS = 3.0
DEEPSEEK_HOST = "api.deepseek.com"
ZERO_IDENTITY = "/var/lib/pi3-kvm/keys/zero_executor"


def hermes_active(run: Callable[..., Any] = subprocess.run) -> bool:
    try:
        result = run(
            [
                "/usr/bin/systemctl",
                "is-active",
                "--quiet",
                "pi3-kvm-hermes-gateway.service",
            ],
            timeout=PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def internet_available(
    environment: Mapping[str, str] = os.environ,
    connect: Callable[..., Any] = socket.create_connection,
) -> bool:
    proxy = environment.get("HTTPS_PROXY") or environment.get("https_proxy")
    try:
        if proxy:
            parsed = urlsplit(proxy)
            if parsed.scheme != "http" or not parsed.hostname or parsed.username:
                return False
            address = (parsed.hostname, parsed.port or 80)
            with connect(address, timeout=PROBE_TIMEOUT_SECONDS) as connection:
                connection.sendall(
                    f"CONNECT {DEEPSEEK_HOST}:443 HTTP/1.1\r\n"
                    f"Host: {DEEPSEEK_HOST}:443\r\n"
                    "Connection: close\r\n\r\n".encode("ascii")
                )
                response = connection.recv(4096)
            first_line = response.split(b"\r\n", 1)[0].split()
            return len(first_line) >= 2 and first_line[1].isdigit() and first_line[1].startswith(b"2")
        with connect((DEEPSEEK_HOST, 443), timeout=PROBE_TIMEOUT_SECONDS):
            return True
    except (OSError, ValueError, socket.timeout):
        return False


def publish_once(
    zero: ZeroClient,
    *,
    hermes_probe: Callable[[], bool] = hermes_active,
    internet_probe: Callable[[], bool] = internet_available,
    now: Callable[[], int] | None = None,
) -> dict[str, object]:
    hermes = bool(hermes_probe())
    internet = bool(internet_probe())
    timestamp = int(time.time()) if now is None else now()
    return zero.update_peer_status(
        True,
        hermes,
        internet,
        timestamp,
    )


def run_forever(
    zero: ZeroClient,
    *,
    hermes_probe: Callable[[], bool] = hermes_active,
    internet_probe: Callable[[], bool] = internet_available,
    now: Callable[[], int] | None = None,
    stop: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> None:
    deadline = monotonic()
    while not stop():
        try:
            publish_once(
                zero,
                hermes_probe=hermes_probe,
                internet_probe=internet_probe,
                now=now,
            )
        except ZeroClientError as error:
            logging.warning("Zero peer heartbeat failed: %s", error)
        deadline += INTERVAL_SECONDS
        sleep(max(0.0, deadline - monotonic()))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run_forever(ZeroClient(ZERO_IDENTITY))


if __name__ == "__main__":
    main()
