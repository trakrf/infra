"""The three files a GL-S10 fetches on a cert update.

  ca.crt      Let's Encrypt's Root YE, which every current intermediate
              (YE1, YE2, YE3) chains to. Pinning the root rather than the
              intermediate means a renewal onto a different intermediate does
              not strand the units. A single cert only: firmware 3.0.3 rejects
              a bundle.
  client.crt  a throwaway self-signed cert. The broker does not ask for client
  client.key  certs, but the unit refuses an update without all three files.
"""

from __future__ import annotations

import datetime as dt
import socket
import ssl

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


class CertError(Exception):
    pass


# Root YE, from https://letsencrypt.org/certificates/. Self-signed, valid to
# 2045. Only the broker's ECDSA leaf chains here (certificate.yaml pins P-256);
# an RSA leaf would chain to Root YR instead and the units would not connect.
ROOT_YE_SHA256 = (
    "E1:4F:FC:AD:5B:00:25:73:10:06:CA:A4:3A:12:1A:22:"
    "D8:E9:70:0F:4F:B9:CF:85:2F:02:A7:08:AA:5D:56:66"
)
ROOT_YE_PEM = b"""\
-----BEGIN CERTIFICATE-----
MIIB2TCCAWCgAwIBAgIRAKQCa6LvbHwg1AR+XmWmk4AwCgYIKoZIzj0EAwMwLjEL
MAkGA1UEBhMCVVMxDTALBgNVBAoTBElTUkcxEDAOBgNVBAMTB1Jvb3QgWUUwHhcN
MjUwOTAzMDAwMDAwWhcNNDUwOTAyMjM1OTU5WjAuMQswCQYDVQQGEwJVUzENMAsG
A1UEChMESVNSRzEQMA4GA1UEAxMHUm9vdCBZRTB2MBAGByqGSM49AgEGBSuBBAAi
A2IABDwS/6vhrcVqcbBo+wgdI3fwn9x7DNJJOY/lTOti0vkwuRN87RhEhTH17E7X
yFjWsPYhIPt/wzOqxTd2b+4ZJNy9ID04YywF9U5zasDVyGSNErVNtz8uSGh5izW8
7j77GaNCMEAwDgYDVR0PAQH/BAQDAgEGMA8GA1UdEwEB/wQFMAMBAf8wHQYDVR0O
BBYEFKPIJlqOoUzQNWP8myPIOq5W809WMAoGCCqGSM49BAMDA2cAMGQCMHhMr8N9
LdL1VQKs9BdV81r76eXRB6mtjuNjzk6/lBsPNToWLTDzGYgtQKO1jl63uAIwGV7m
onyF377c+MM1oqVNs17sgu7F9YKZwgLmVbeOMDbKAXHtKMDLbiGllCcs8f47
-----END CERTIFICATE-----
"""
ROOT_YE = x509.load_pem_x509_certificate(ROOT_YE_PEM)


def fetch_chain(host: str, port: int = 8883, timeout: float = 10) -> list[x509.Certificate]:
    """The chain the broker presents, leaf first, after normal verification."""
    ctx = ssl.create_default_context()
    # The units speak TLS 1.2 only; look at the chain they will see.
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            ders = tls.get_unverified_chain()
    return [x509.load_der_x509_certificate(d) for d in ders]


def issuing_intermediate(chain: list[x509.Certificate]) -> x509.Certificate:
    """The cert in the presented chain that signed the leaf (chain[0])."""
    leaf = chain[0]
    for cand in chain[1:]:
        if cand.subject != leaf.issuer:
            continue
        try:
            leaf.verify_directly_issued_by(cand)
        except (InvalidSignature, ValueError, TypeError):
            continue
        return cand
    raise CertError(f"broker chain has no verified issuer for leaf {leaf.subject.rfc4514_string()}")


def chains_to(chain: list[x509.Certificate], root: x509.Certificate) -> x509.Certificate:
    """The leaf's issuing intermediate, once checked to be signed by `root`.

    A unit pinned to `root` connects only if this holds, so check it before
    serving the root rather than finding out from a unit that never connects.
    """
    inter = issuing_intermediate(chain)
    try:
        inter.verify_directly_issued_by(root)
    except (InvalidSignature, ValueError, TypeError):
        raise CertError(
            f"broker intermediate {inter.subject.rfc4514_string()} is not signed by "
            f"{root.subject.rfc4514_string()}: units pinned to it will not connect"
        ) from None
    return inter


def describe(cert: x509.Certificate) -> str:
    fp = cert.fingerprint(hashes.SHA256()).hex(":").upper()
    return (
        f"{cert.subject.rfc4514_string()}  "
        f"(expires {cert.not_valid_after_utc:%Y-%m-%d})  sha256 {fp}"
    )


def pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def dummy_client_pair() -> tuple[bytes, bytes]:
    """A fresh self-signed RSA-2048 cert and its PKCS#8 key, both PEM."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "gls10-dummy")])
    now = dt.datetime.now(dt.UTC)
    crt = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=3650))
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return crt.public_bytes(serialization.Encoding.PEM), key_pem


def bundle_for(host: str, port: int = 8883) -> tuple[dict[str, bytes], x509.Certificate]:
    """The three files, with Root YE as ca.crt, and the broker's intermediate."""
    inter = chains_to(fetch_chain(host, port), ROOT_YE)
    crt, key = dummy_client_pair()
    return {"ca.crt": pem(ROOT_YE), "client.crt": crt, "client.key": key}, inter
