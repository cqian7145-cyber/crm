"""HTTP reader for untrusted websites. Resolve and pin every hop before connecting."""

import ipaddress
import socket
import time
from urllib.parse import urljoin

import httpx

LIMIT = 2 * 1024 * 1024


def resolve(url):
    target = httpx.URL(url)
    if (
        target.scheme not in ("https", "http")
        or not target.host
        or target.userinfo
        or target.port is not None
        or "%" in target.host
    ):
        raise ValueError("Unsupported public URL")
    records = socket.getaddrinfo(
        target.host, 443 if target.scheme == "https" else 80, type=socket.SOCK_STREAM
    )
    addresses = [ipaddress.ip_address(r[4][0]) for r in records]
    if not addresses or any(
        not a.is_global or a.is_multicast or a.is_reserved or a.is_loopback
        for a in addresses
    ):
        raise ValueError("Non-public destination")
    return target, target.copy_with(host=str(addresses[0]))


def get_public(url, timeout=15.0):
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        for _ in range(4):
            target, pinned = resolve(url)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out")
            client.cookies.clear()
            with client.stream(
                "GET",
                pinned,
                timeout=remaining,
                headers={
                    "Host": target.netloc.decode("ascii"),
                    "Accept-Encoding": "identity",
                },
                extensions={"sni_hostname": target.raw_host.decode("ascii")},
            ) as response:
                if response.is_redirect:
                    url = urljoin(str(target), response.headers["location"])
                    continue
                response.raise_for_status()
                if (
                    response.headers.get("content-encoding", "identity").lower()
                    != "identity"
                ):
                    raise ValueError("Compressed content refused")
                data = bytearray()
                for chunk in response.iter_raw():
                    if len(data) + len(chunk) > LIMIT or time.monotonic() > deadline:
                        raise ValueError("Public response exceeded budget")
                    data.extend(chunk)
                return httpx.Response(
                    response.status_code,
                    headers=response.headers,
                    content=bytes(data),
                    request=httpx.Request("GET", target),
                )
    raise ValueError("Too many redirects")
