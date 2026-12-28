"""URL validation and canonicalization.

CurioFeed never fetches item URLs. They are still validated so that stored links
cannot point at script schemes or internal services if a later feature (or a
reader's click) follows them. Hostnames are not resolved: any code that starts
fetching them must also check the resolved address.
"""

import ipaddress
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_URL_LENGTH = 2000
_TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid"}
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")


class UnsafeURL(ValueError):
    pass


def _check_host(host: str) -> str:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not address.is_global or address.is_multicast:
            raise UnsafeURL("non-public IP address")
        return f"[{address.compressed}]" if address.version == 6 else address.compressed
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UnsafeURL("invalid hostname") from exc
    labels = host.split(".")
    if len(labels) < 2 or not all(_LABEL.match(label) for label in labels):
        raise UnsafeURL("hostname must be a public domain name")
    # Rejects shorthand and hex IPv4 forms such as 127.1 or 0x7f.0.0.1.
    if not labels[-1][0].isalpha() or host.endswith(_BLOCKED_SUFFIXES):
        raise UnsafeURL("hostname is not publicly routable")
    return host


def canonical_url(url: str) -> str:
    """Return the normalized form used as the deduplication key."""
    url = url.strip()
    if len(url) > MAX_URL_LENGTH or any(c <= " " or c == "\\" for c in url):
        raise UnsafeURL("URL is too long or contains forbidden characters")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURL("malformed URL") from exc
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise UnsafeURL("only http and https URLs are accepted")
    if parts.username is not None or parts.password is not None:
        raise UnsafeURL("credentials in URLs are not accepted")
    if not parts.hostname:
        raise UnsafeURL("missing hostname")
    netloc = _check_host(parts.hostname.rstrip("."))
    if port and port != {"http": 80, "https": 443}[scheme]:
        netloc = f"{netloc}:{port}"
    query = urlencode(sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING
    ))
    return urlunsplit((scheme, netloc, parts.path.rstrip("/") or "/", query, ""))
