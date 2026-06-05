"""Lazy lifecycle management for the ``helix.HelixSession`` device connection.

The MCP server may run for a long time and the device may not be reachable when
it starts (e.g. no hardware, or the user hasn't powered the Stadium on yet), so
the session is created lazily on first use and cached. A pre-built session can
be injected for testing (the repo ships ``FakeSession`` mocks).
"""

from __future__ import annotations

import os

from helix import HelixSession
from helix.discovery import HelixDiscoveryError, discover_first_service


class NotConnectedError(RuntimeError):
    """Raised when a device operation is attempted but no device is reachable."""


# Environment variables for configuring the device endpoint without code changes.
ENV_HOST = "HELIX_HOST"
ENV_PORT_2001 = "HELIX_PORT_2001"
ENV_PORT_2002 = "HELIX_PORT_2002"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ[name])
    except (KeyError, ValueError):
        return default


class ConnectionManager:
    """Creates, caches, and tears down a :class:`HelixSession`.

    Parameters
    ----------
    host:
        Device hostname/IP, or ``"auto"`` for mDNS discovery. Defaults to the
        ``HELIX_HOST`` environment variable.
    session_factory:
        Callable returning a ready (already connected) session. Used by tests to
        inject a ``FakeSession``; production code uses the default factory which
        builds and connects a real :class:`HelixSession`.
    """

    def __init__(
        self,
        host: str | None = None,
        port_2001: int | None = None,
        port_2002: int | None = None,
        *,
        session_factory=None,
        connect_timeout: float = 5.0,
    ):
        self.host = host if host is not None else os.environ.get(ENV_HOST)
        self.port_2001 = port_2001 if port_2001 is not None else _int_env(ENV_PORT_2001, 2001)
        self.port_2002 = port_2002 if port_2002 is not None else _int_env(ENV_PORT_2002, 2002)
        self.connect_timeout = connect_timeout
        self._session_factory = session_factory
        self._session = None
        self._connected_host: str | None = None

    @property
    def is_connected(self) -> bool:
        return self._session is not None

    @property
    def connected_host(self) -> str | None:
        """The host we are currently connected to, or None if not connected."""
        return self._connected_host

    def _resolve_host(self, override: str | None) -> str:
        host = override or self.host
        if not host:
            raise NotConnectedError(
                "No Helix device host configured. Set the HELIX_HOST environment "
                "variable (e.g. helix.local or an IP address), pass host= to connect, "
                "or use 'auto' for mDNS discovery."
            )
        if host == "auto":
            try:
                service = discover_first_service(timeout=self.connect_timeout)
            except HelixDiscoveryError as exc:
                raise NotConnectedError(
                    f"mDNS discovery failed: {exc}. On Windows, Bonjour/dns-sd may not "
                    "be installed -- pass an explicit host instead."
                ) from exc
            return service.host
        return host

    def connect(self, host: str | None = None):
        """(Re)connect, returning the live session. Idempotent if already up."""
        if self._session is not None and host is None:
            return self._session
        self.close()
        if self._session_factory is not None:
            self._session = self._session_factory()
            self._connected_host = host or self.host or "<injected>"
            return self._session
        resolved = self._resolve_host(host)
        session = HelixSession(
            resolved,
            port_2001=self.port_2001,
            port_2002=self.port_2002,
            timeout=self.connect_timeout,
        )
        try:
            session.connect()
        except OSError as exc:
            raise NotConnectedError(f"Could not connect to Helix device at {resolved}: {exc}") from exc
        self._session = session
        self._connected_host = resolved
        return session

    def get_session(self):
        """Return the live session, connecting lazily if needed."""
        if self._session is None:
            self.connect()
        return self._session

    def close(self) -> None:
        if self._session is not None:
            try:
                close = getattr(self._session, "close", None)
                if callable(close):
                    close()
            except Exception:
                pass
        self._session = None
        self._connected_host = None
