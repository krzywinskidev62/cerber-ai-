"""
Offline guard — offline_guard.py
F.R.I.D.A.Y. works on this computer: it talks to the local Ollama server and to nothing outside it
(ALLOWED_HOSTS is empty; add a host name there to let one service through). install() (called first thing at start-up) makes that a
rule of the process instead of a habit of the code:

- every TCP/UDP connection and every DNS lookup to anything that is not loopback or an allowed host is refused
  before a packet leaves (sockets, so httpx, urllib, ... all hit the same wall). An allowed host may
  only be reached at the addresses its own name resolved to — a bare IP or another name never gets through;
- the embedded Chromium (chat bubbles with HTML) gets a dead proxy and no name resolution, plus its own
  background traffic (updates, safe-browsing, pings) switched off;
- libraries that like to phone home (HuggingFace model checks, telemetry) are told they are offline.

Programs the user runs explicitly from the terminal tool are separate processes and are not affected.
"""
from __future__ import annotations

import errno
import ipaddress
import os
import socket
from typing import Any

LOOPBACK_NAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})

# Internet services F.R.I.D.A.Y. may use. Empty: this edition ships without any online connector.
ALLOWED_HOSTS: frozenset = frozenset()
_allowed_ips: set = set()                          # addresses the allowed names resolved to (filled by getaddrinfo)
_allowed_hosts = ALLOWED_HOSTS                     # what this process may reach — install(allowed_hosts=…) changes it

_CHROMIUM_FLAGS = (
    '--proxy-server=http://127.0.0.1:9 --host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1" '
    "--disable-background-networking --disable-component-update --disable-domain-reliability "
    "--disable-sync --no-pings --disable-features=SafeBrowsing,Translate,OptimizationHints,MediaRouter"
)


class OfflineError(ConnectionRefusedError):
    """Raised instead of connecting anywhere outside this computer."""


def is_local(host: Any) -> bool:
    if host is None:
        return True                          # getaddrinfo(None, port): a local bind address
    name = (host.decode() if isinstance(host, bytes) else str(host)).strip().strip("[]").lower()
    if name in LOOPBACK_NAMES or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _name(host: Any) -> str:
    return (host.decode() if isinstance(host, bytes) else str(host)).strip().rstrip(".").lower()


def _host_allowed(name: str) -> bool:
    """An allowed name. An entry starting with a dot ('.google.com') allows that domain and its subdomains."""
    if name in _allowed_hosts:
        return True
    return any(h.startswith(".") and (name.endswith(h) or name == h[1:]) for h in _allowed_hosts)


def is_allowed(host: Any) -> bool:
    """Loopback, an allowed service name, or an address one of those names resolved to."""
    return is_local(host) or _host_allowed(_name(host)) or _name(host).split("%", 1)[0] in _allowed_ips


def _refuse(host: Any) -> OfflineError:
    return OfflineError(errno.ECONNREFUSED, f"F.R.I.D.A.Y. działa offline — połączenie z {host} zablokowane "
                                            f"(dozwolone: {', '.join(sorted(_allowed_hosts)) or 'tylko ten komputer'})")


def install(allowed_hosts: Any = None) -> None:
    """Idempotent: safe to call from every entry point. `allowed_hosts` replaces ALLOWED_HOSTS for this process
    (for separate helper processes); it can only be set by the first call."""
    global _allowed_hosts
    if getattr(socket, "_friday_offline", False):
        return
    if allowed_hosts is not None:
        _allowed_hosts = frozenset(_name(h) for h in allowed_hosts)
    inet = (socket.AF_INET, socket.AF_INET6)
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex
    orig_sendto = socket.socket.sendto
    orig_getaddrinfo = socket.getaddrinfo
    orig_gethostbyname = socket.gethostbyname
    orig_gethostbyname_ex = socket.gethostbyname_ex

    def connect(self: socket.socket, address: Any) -> None:
        if self.family in inet and not is_allowed(address[0]):
            raise _refuse(address[0])
        return orig_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        if self.family in inet and not is_allowed(address[0]):
            return errno.ECONNREFUSED
        return orig_connect_ex(self, address)

    def sendto(self: socket.socket, data: Any, *args: Any) -> int:
        address = args[-1]
        if self.family in inet and isinstance(address, tuple) and not is_local(address[0]):
            raise _refuse(address[0])
        return orig_sendto(self, data, *args)

    def _blocked_name(host: Any) -> socket.gaierror:
        return socket.gaierror(socket.EAI_NONAME, f"F.R.I.D.A.Y. działa offline — nazwa {host} nie jest rozwiązywana")

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if is_local(host):
            return orig_getaddrinfo(host, *args, **kwargs)
        if not _host_allowed(_name(host)):
            raise _blocked_name(host)
        res = orig_getaddrinfo(host, *args, **kwargs)
        _allowed_ips.update(str(info[4][0]).split("%", 1)[0] for info in res)
        return res

    def gethostbyname(host: str) -> str:
        if is_local(host):
            return orig_gethostbyname(host)
        if not _host_allowed(_name(host)):
            raise _blocked_name(host)
        ip = orig_gethostbyname(host)
        _allowed_ips.add(ip)
        return ip

    def gethostbyname_ex(host: str) -> Any:
        if is_local(host):
            return orig_gethostbyname_ex(host)
        if not _host_allowed(_name(host)):
            raise _blocked_name(host)
        res = orig_gethostbyname_ex(host)
        _allowed_ips.update(res[2])
        return res

    socket.socket.connect = connect                  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex            # type: ignore[method-assign]
    socket.socket.sendto = sendto                    # type: ignore[method-assign]
    socket.getaddrinfo = getaddrinfo
    socket.gethostbyname = gethostbyname
    socket.gethostbyname_ex = gethostbyname_ex
    setattr(socket, "_friday_offline", True)

    # libraries that check for updates or send usage statistics by themselves
    for key, value in (("HF_HUB_OFFLINE", "1"), ("TRANSFORMERS_OFFLINE", "1"), ("HF_HUB_DISABLE_TELEMETRY", "1"),
                       ("ANONYMIZED_TELEMETRY", "False"), ("DO_NOT_TRACK", "1")):
        os.environ[key] = value
    # the embedded Chromium reads its flags when it starts — this runs before the first QApplication
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "--host-resolver-rules" not in flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + " " + _CHROMIUM_FLAGS).strip()
