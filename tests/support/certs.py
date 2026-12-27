"""Throw-away certificate authority for tests.

Why: the library must verify TLS certificates (never disabled). So the simulator needs
a certificate the client can actually verify. We create a tiny private CA per test run,
sign a server certificate with it, and hand the CA file to the client as its trust store.
"""

from __future__ import annotations

import datetime
import ipaddress
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


@dataclass(frozen=True)
class Pki:
    """Paths to the generated files."""

    ca_cert: Path  # give THIS to the client as ca_bundle
    server_cert: Path  # give this to vcsim / the fault proxy
    server_key: Path


def _new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _write(path: Path, data: bytes) -> None:
    path.write_bytes(data)


def make_pki(
    directory: Path,
    *,
    name: str = "vcsim",
    server_names=("localhost",),
    server_ips=("127.0.0.1",),
) -> Pki:
    """Create a CA plus a server certificate valid for ``server_ips`` and ``server_names``."""
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    valid_from, valid_to = now - datetime.timedelta(days=1), now + datetime.timedelta(days=2)

    ca_key = _new_key()
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(_name(f"{name} test CA"))
        .issuer_name(_name(f"{name} test CA"))
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(valid_from)
        .not_valid_after(valid_to)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )

    server_key = _new_key()
    alt_names = [x509.IPAddress(ipaddress.ip_address(ip)) for ip in server_ips]
    alt_names += [x509.DNSName(n) for n in server_names]
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(_name(f"{name} server"))
        .issuer_name(ca_cert.subject)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(valid_from)
        .not_valid_after(valid_to)
        .add_extension(x509.SubjectAlternativeName(alt_names), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    pem = serialization.Encoding.PEM
    paths = Pki(
        ca_cert=directory / f"{name}-ca.pem",
        server_cert=directory / f"{name}-server.pem",
        server_key=directory / f"{name}-server-key.pem",
    )
    _write(paths.ca_cert, ca_cert.public_bytes(pem))
    _write(paths.server_cert, server_cert.public_bytes(pem))
    _write(
        paths.server_key,
        server_key.private_bytes(
            pem, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
        ),
    )
    return paths
