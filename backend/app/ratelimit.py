"""Per-IP rate limits for endpoints anyone can reach without a care team (free sign-up).

In memory: the API is one uvicorn worker on one server (Dockerfile, infra/modules/app/host.tf), so one
process sees every request. Run more workers or servers and each keeps its own count, so the limit
multiplies; move it to the database or a WAF rule then.

The client's address: behind CloudFront (the origin secret is set, so nothing reaches the API any other
way) it is the last X-Forwarded-For entry, which CloudFront appends itself; anything before it was sent
by the client and can't be trusted. Without CloudFront (local development) it is the socket's address.
IPv6 addresses count by their /64: one home or phone usually gets a whole /64 and can pick any address in it.
"""

from collections import deque
from http import HTTPStatus
import ipaddress
import threading
import time

from fastapi import Request

from .deps import ApiError

SIGNUPS_PER_HOUR = 10  # per address: generous for a household or a care home sharing one connection
MAX_ADDRESSES = 10_000  # forget the oldest beyond this, so memory stays bounded


class SlidingWindow:
    """At most `limit` hits per key in any `seconds`-long window."""

    def __init__(self, limit, seconds, clock=time.monotonic):
        self.limit, self.seconds, self.clock = limit, seconds, clock
        self.hits = {}
        self.lock = threading.Lock()

    def allow(self, key):
        now = self.clock()
        with self.lock:
            hits = self.hits.pop(key, None) or deque()
            while hits and hits[0] <= now - self.seconds:
                hits.popleft()
            allowed = len(hits) < self.limit
            if allowed:
                hits.append(now)
            self.hits[key] = hits  # re-inserted last: dicts keep order, so the first key is the oldest
            while len(self.hits) > MAX_ADDRESSES:
                del self.hits[next(iter(self.hits))]
            return allowed


def client_address(request: Request):
    if request.app.state.settings.origin_secret:
        forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
        if forwarded:
            return forwarded[-1]
    return request.client.host if request.client else "unknown"


def rate_key(address):
    """What the limit counts by: an IPv4 address as is, an IPv6 address by its /64 network."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address  # "unknown", or something odd: counted as given
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped is not None:  # ::ffff:a.b.c.d is an IPv4 client
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network(f"{ip}/64", strict=False))


def limit_signups(request: Request):
    """429 too_many_signups past SIGNUPS_PER_HOUR from one address (or IPv6 /64). Called once a sign-up has
    passed its checks, so refused attempts (already set up, a clinician) don't count."""
    if not request.app.state.signup_limit.allow(rate_key(client_address(request))):
        raise ApiError(HTTPStatus.TOO_MANY_REQUESTS, "Too many accounts have been made from here recently. "
                       "Please try again in an hour.", "too_many_signups")
