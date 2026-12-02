"""Public Open-Meteo allowlist.

Only two HTTPS GET endpoints are acceptable. ``naviguide.fr``,
``escales.naviguide.fr``, ``blueintelligence.online``, and every other host
are refused before a client can be asked to send anything. Refusal messages
never include the URL.
"""

from __future__ import annotations

from urllib.parse import urlsplit

MARINE_HOST = "marine-api.open-meteo.com"
FORECAST_HOST = "api.open-meteo.com"
MARINE_PATH = "/v1/marine"
FORECAST_PATH = "/v1/forecast"
MARINE_ENDPOINT = f"https://{MARINE_HOST}{MARINE_PATH}"
FORECAST_ENDPOINT = f"https://{FORECAST_HOST}{FORECAST_PATH}"

ALLOWED_PATHS = {
    MARINE_HOST: MARINE_PATH,
    FORECAST_HOST: FORECAST_PATH,
}

# Named on purpose. These are not implied by "anything else": callers and
# tests can see the expedition hosts that must never be contacted.
DENIED_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)

_HOST_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


class UpstreamViolation(RuntimeError):
    """A URL this package must not request.

    ``code`` is ``denied`` for the explicit denylist and ``not_allowlisted``
    for every other rejection. ``str(error)`` is a fixed sentence.
    """

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__("upstream request refused")


def assert_allowed_url(method: str, url: str) -> None:
    """Allow one public Open-Meteo GET, or raise ``UpstreamViolation``."""

    if not isinstance(url, str) or not isinstance(method, str):
        raise UpstreamViolation("not_allowlisted")
    # The denylist wins even when the string is otherwise malformed: a query
    # that embeds a second URL (and therefore a second "://") is still denied.
    if text_mentions_denied_host(url):
        raise UpstreamViolation("denied")
    if url != url.strip() or any(char.isspace() for char in url) or "\\" in url:
        raise UpstreamViolation("not_allowlisted")
    if url.lower().count("://") != 1:
        raise UpstreamViolation("not_allowlisted")
    parsed = urlsplit(url)
    host = _hostname(parsed.hostname)
    if _is_denied(host):
        raise UpstreamViolation("denied")
    path = parsed.path.rstrip("/") or "/"
    allowed_path = ALLOWED_PATHS.get(host)
    if (
        method.upper() != "GET"
        or parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.port is not None
        or parsed.fragment
        or "@" in parsed.netloc
        or allowed_path is None
        or path != allowed_path
    ):
        raise UpstreamViolation("not_allowlisted")


def text_mentions_denied_host(text: str) -> bool:
    """True when ``text`` contains a denied host as a hostname label sequence."""

    if not isinstance(text, str) or not text:
        return False
    lowered = text.lower()
    for domain in DENIED_HOSTS:
        start = 0
        while True:
            index = lowered.find(domain, start)
            if index < 0:
                break
            before = lowered[index - 1] if index else ""
            after_at = index + len(domain)
            after = lowered[after_at] if after_at < len(lowered) else ""
            if before not in _HOST_CHARS and after not in _HOST_CHARS:
                return True
            start = index + 1
    return False


def _hostname(raw: str | None) -> str:
    if not raw:
        return ""
    host = raw.strip().lower().rstrip(".")
    if not host:
        return ""
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return ""


def _is_denied(host: str) -> bool:
    if not host:
        return False
    for domain in DENIED_HOSTS:
        if host == domain or host.endswith("." + domain):
            return True
    return False
