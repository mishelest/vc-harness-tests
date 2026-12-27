"""A tiny HTTPS proxy that sits between the library and vcsim and breaks things on purpose.

    library  --->  FaultProxy  --->  vcsim
                   (rules)

vcsim cannot say "make the next PowerOnVM fail" or "kill the connection". The proxy can.
It looks at each SOAP request, finds the method name (e.g. ``PowerOnVM_Task``) and, if a
rule matches, does something nasty instead of (or after) forwarding the request.

Rules are applied a limited number of times (``times=``), then the proxy forwards
normally again. So "fail the first call, let the retry succeed" is easy to write.

This file is test infrastructure. It has its own tests in tests/unit/test_fault_proxy.py.
"""

from __future__ import annotations

import http.client
import re
import ssl
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, List, Optional

# First element inside <soapenv:Body>, e.g. <PowerOnVM_Task xmlns="urn:vim25">
_REQUEST_NAME = re.compile(rb"<(?:\w+:)?Body>\s*<(?:\w+:)?(\w+)")

ANY_REQUEST = "*"

# A SOAP fault body, as vCenter would send it. ``{type}`` / ``{extra}`` are filled in below.
_FAULT_TEMPLATE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<soapenv:Envelope xmlns:soapenc="http://schemas.xmlsoap.org/soap/encoding/" '
    'xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
    'xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><soapenv:Body><soapenv:Fault>'
    "<faultcode>ServerFaultCode</faultcode><faultstring>{message}</faultstring>"
    '<detail><{type}Fault xmlns="urn:vim25" xsi:type="{type}">{extra}</{type}Fault></detail>'
    "</soapenv:Fault></soapenv:Body></soapenv:Envelope>"
)


def soap_fault(fault_type: str, message: str, extra_xml: str = "") -> bytes:
    """Build a SOAP fault response. ``fault_type`` is a vSphere fault name, e.g. 'NoPermission'."""
    return _FAULT_TEMPLATE.format(type=fault_type, message=message, extra=extra_xml).encode()


def parse_request_name(body: bytes) -> Optional[str]:
    """Return the SOAP method name in a request body, or None if it is not a SOAP call."""
    match = _REQUEST_NAME.search(body[:2000])
    return match.group(1).decode() if match else None


@dataclass
class Rule:
    """One instruction for the proxy. Build them with the helper functions below."""

    request: str  # SOAP method name, or ANY_REQUEST
    apply: Callable[["Exchange"], bool]  # returns True when it fully handled the exchange
    times: Optional[int] = 1  # None = forever
    description: str = ""
    hits: int = field(default=0)


@dataclass
class Exchange:
    """What a rule gets to work with."""

    handler: "_Handler"
    request_name: Optional[str]
    forward: Callable[[], "tuple[int, List[tuple[str, str]], bytes]"]
    send: Callable[[int, "List[tuple[str, str]]", bytes], None]


# ---------------------------------------------------------------------------
# Rule builders - these are what tests use
# ---------------------------------------------------------------------------
def delay(request: str, seconds: float, times: Optional[int] = 1) -> Rule:
    """Wait ``seconds`` before forwarding the request (simulates a slow vCenter)."""

    def apply(exchange: Exchange) -> bool:
        time.sleep(seconds)
        return False  # not handled: continue to the normal forwarding

    return Rule(request, apply, times, f"delay {request} by {seconds}s")


def respond_with_fault(
    request: str, fault_type: str, message: str, extra_xml: str = "", times: Optional[int] = 1
) -> Rule:
    """Answer with a vSphere fault WITHOUT asking vcsim (e.g. NoPermission, NotAuthenticated)."""

    def apply(exchange: Exchange) -> bool:
        exchange.send(500, [("Content-Type", "text/xml; charset=utf-8")],
                      soap_fault(fault_type, message, extra_xml))  # fmt: skip
        return True

    return Rule(request, apply, times, f"fault {fault_type} for {request}")


def drop_connection(request: str, times: Optional[int] = 1) -> Rule:
    """Close the TCP connection without answering (simulates a network failure)."""

    def apply(exchange: Exchange) -> bool:
        exchange.handler.close_connection = True
        exchange.handler.connection.close()
        return True

    return Rule(request, apply, times, f"drop connection on {request}")


def drop_after_forward(request: str, times: Optional[int] = 1) -> Rule:
    """Let vcsim EXECUTE the request, then kill the connection before the answer arrives.

    This is the nastiest real-world failure: the client sees an error, but the operation
    actually happened. The library must treat the outcome as unknown.
    """

    def apply(exchange: Exchange) -> bool:
        exchange.forward()
        exchange.handler.close_connection = True
        exchange.handler.connection.close()
        return True

    return Rule(request, apply, times, f"execute {request}, then drop the connection")


def run_before(request: str, action: Callable[[], None], times: Optional[int] = 1) -> Rule:
    """Run ``action()`` (e.g. a change made by 'someone else') just before forwarding."""

    def apply(exchange: Exchange) -> bool:
        action()
        return False  # continue with normal forwarding

    return Rule(request, apply, times, f"run an action before {request}")


def rewrite_response(
    pattern: str, replacement: str, request: str = ANY_REQUEST, times: Optional[int] = None
) -> Rule:
    """Forward normally, but change the answer: regex ``pattern`` -> ``replacement``."""
    regex = re.compile(pattern.encode())

    def apply(exchange: Exchange) -> bool:
        status, headers, body = exchange.forward()
        exchange.send(status, headers, regex.sub(replacement.encode(), body))
        return True

    return Rule(request, apply, times, f"rewrite {pattern!r} in responses to {request}")


# ---------------------------------------------------------------------------
# The proxy itself
# ---------------------------------------------------------------------------
class FaultProxy:
    def __init__(
        self,
        upstream_host: str,
        upstream_port: int,
        *,
        cert_file: Path,
        key_file: Path,
        upstream_ca: Path,
    ) -> None:
        self._upstream = (upstream_host, upstream_port)
        self._upstream_context = ssl.create_default_context(cafile=str(upstream_ca))
        self._rules: List[Rule] = []
        self._lock = threading.Lock()
        self.seen_requests: List[str] = []  # names of all SOAP calls that passed through

        proxy = self

        class Handler(_Handler):
            owner = proxy

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert_file), str(key_file))
        self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def start(self) -> "FaultProxy":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def add_rule(self, rule: Rule) -> Rule:
        with self._lock:
            self._rules.append(rule)
        return rule

    def _next_rule(self, request_name: Optional[str]) -> Optional[Rule]:
        with self._lock:
            for rule in self._rules:
                matches = rule.request in (ANY_REQUEST, request_name)
                if matches and (rule.times is None or rule.hits < rule.times):
                    rule.hits += 1
                    return rule
        return None

    def _forward(self, method: str, path: str, headers: dict, body: bytes):  # type: ignore[no-untyped-def]
        connection = http.client.HTTPSConnection(
            *self._upstream, context=self._upstream_context, timeout=60
        )
        try:
            connection.request(method, path, body=body or None, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            skip = {"transfer-encoding", "connection", "content-length"}
            kept = [(k, v) for k, v in response.getheaders() if k.lower() not in skip]
            return response.status, kept, payload
        finally:
            connection.close()


class _Handler(BaseHTTPRequestHandler):
    owner: FaultProxy
    protocol_version = "HTTP/1.1"  # keep-alive, like a real vCenter

    def log_message(self, format: str, *args: object) -> None:  # silence default stderr logging
        pass

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        name = parse_request_name(body)
        if name:
            self.owner.seen_requests.append(name)

        passthrough_headers = {
            k: v
            for k, v in self.headers.items()
            if k.lower() not in {"host", "content-length", "connection"}
        }

        def forward():  # type: ignore[no-untyped-def]
            return self.owner._forward(self.command, self.path, passthrough_headers, body)

        def send(status: int, headers, payload: bytes) -> None:  # type: ignore[no-untyped-def]
            self.send_response(status)
            for key, value in headers:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        rule = self.owner._next_rule(name)
        if rule is not None and rule.apply(Exchange(self, name, forward, send)):
            return
        try:
            status, headers, payload = forward()
        except OSError:  # vcsim is gone (e.g. test teardown): answer like a broken gateway
            send(502, [("Content-Type", "text/plain")], b"upstream unavailable")
            return
        send(status, headers, payload)

    do_GET = do_POST = do_PUT = _handle  # noqa: N815
