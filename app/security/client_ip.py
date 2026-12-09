"""Client IP resolution behind optional trusted proxies, and salted IP hashing.

``X-Forwarded-For`` is only honoured when the direct peer is a configured
trusted proxy. The header is read right to left (each proxy appends the
address it saw) and the first address that is not itself a trusted proxy is
the client. Entries further left are client-controlled and never trusted.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from collections.abc import Iterable
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network

from pydantic import SecretStr

logger = logging.getLogger(__name__)

Network = IPv4Network | IPv6Network


def parse_networks(values: Iterable[str]) -> list[Network]:
    return [ip_network(v, strict=False) for v in values]


def _is_trusted(ip: IPv4Address | IPv6Address, trusted: list[Network]) -> bool:
    return any(ip in net for net in trusted)


def resolve_client_ip(peer: str | None, forwarded_for: str | None, trusted: list[Network]) -> str:
    if not peer:
        return "unknown"
    try:
        peer_ip = ip_address(peer)
    except ValueError:
        return peer
    if not forwarded_for or not _is_trusted(peer_ip, trusted):
        return str(peer_ip)
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    for hop in reversed(hops):
        try:
            hop_ip = ip_address(hop)
        except ValueError:
            return str(peer_ip)  # malformed chain: don't guess
        if not _is_trusted(hop_ip, trusted):
            return str(hop_ip)
    return str(peer_ip)


class IPHasher:
    """Keyed hash (HMAC-SHA256) so raw client IPs are never stored or logged."""

    def __init__(self, salt: SecretStr | None) -> None:
        value = salt.get_secret_value() if salt else ""
        if not value.strip():
            logger.warning("IP_HASH_SALT is not set; using a random per-process salt")
            value = secrets.token_hex(32)
        self._key = value.encode()

    def __call__(self, ip: str) -> str:
        return hmac.new(self._key, ip.encode(), hashlib.sha256).hexdigest()[:16]
