"""Loaded by every Python the tests start: no connection to anything that could be real.

With empty settings the app falls back to the usual addresses, and on a computer that runs Echo a real memory store, a real
model server and the real app are listening there. Tests start their own on a free port. (On 2026-12-30 a test's helper
program was found to have written its made-up entries into a real store on every run.)
"""
import socket

REAL_PORTS = {8765, 8090, 11434, 6333}


class ReachedOut(ConnectionRefusedError):
    pass


def _guard(real):
    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple):
            host, port = str(address[0]), address[1]
            if port in REAL_PORTS or not (host in ("localhost", "::1", "0.0.0.0") or host.startswith("127.")):
                raise ReachedOut(111, f"a test tried to reach {host}:{port}, which could be real")
        return real(self, address)
    connect.guarded = True
    return connect


for _n in ("connect", "connect_ex"):
    if not getattr(getattr(socket.socket, _n), "guarded", False):
        setattr(socket.socket, _n, _guard(getattr(socket.socket, _n)))
