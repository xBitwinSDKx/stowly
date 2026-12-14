"""Bausteine der Tests zum Zertifikat für HTTPS (seit 0.8.0): eine eigene CA, wie sie ``pi/make-cert.sh``
anlegt, und Zertifikate mit genau den Merkmalen, die ``stowly_print.certificate`` prüft.

Nur in den Tests gibt es ``cryptography``; der Druckdienst selbst kommt ohne aus.
"""

import ipaddress
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

# Wie das Zertifikat des Pi in den Beispielen: Heimnetz, Name im lokalen Netz.
PI_ADDRESS = "192.168.1.20"
PI_NAME = "stowly-drucker.local"

# Der ganze Wortlaut zu einem Schlüssel mit Kennwort (``certificate.PASSWORD``), wie ihn jede Meldung einsetzt:
# ein ganzer Satz mit Punkt, auch wenn dahinter noch etwas kommt.
PASSWORD_TEXT = (
    "Der Schlüssel ist mit Kennwort geschützt; der Dienst startet ohne Eingabe und kann ihn nicht öffnen. "
    "Ohne Kennwort ablegen: openssl pkey -in ALT.key -out NEU.key."
)


def new_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


class HomeCa:
    """Eine eigene CA. ``common_name`` None: nur O im Namen, wie bei manchen Heim-CAs."""

    def __init__(
        self, common_name: str | None = "Meine Heim-CA", organization: str | None = "Familie"
    ) -> None:
        self.key = new_key()
        attributes = []
        if common_name is not None:
            attributes.append(x509.NameAttribute(NameOID.COMMON_NAME, common_name))
        if organization is not None:
            attributes.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization))
        self.name = x509.Name(attributes)
        now = datetime.now(UTC)
        self.certificate = (
            x509.CertificateBuilder()
            .subject_name(self.name)
            .issuer_name(self.name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(self.key, hashes.SHA256())
        )

    def issue(
        self,
        key: Any = None,
        *,
        ips: Sequence[str] = (PI_ADDRESS,),
        dns: Sequence[str] = (PI_NAME,),
        usage: Sequence[x509.ObjectIdentifier] | None = (ExtendedKeyUsageOID.SERVER_AUTH,),
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        ca: bool = False,
        authority_key_identifier: bool = True,
    ) -> tuple[x509.Certificate, Any]:
        """Ein Zertifikat für den Pi; ``usage`` None: ohne Extended Key Usage. Liefert Zertifikat und Schlüssel."""
        key = key or new_key()
        now = datetime.now(UTC)
        sans: list[x509.GeneralName] = [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
        sans += [x509.DNSName(name) for name in dns]
        builder = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "stowly-drucker")]))
            .issuer_name(self.name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(valid_from or now - timedelta(hours=1))
            .not_valid_after(valid_until or now + timedelta(days=400))
        )
        if sans:
            builder = builder.add_extension(x509.SubjectAlternativeName(sans), critical=False)
        if usage is not None:
            builder = builder.add_extension(x509.ExtendedKeyUsage(list(usage)), critical=False)
        if ca:
            builder = builder.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        if authority_key_identifier:
            builder = builder.add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key()), critical=False
            )
        return builder.sign(self.key, hashes.SHA256()), key

    @property
    def pem(self) -> bytes:
        return self.certificate.public_bytes(serialization.Encoding.PEM)


def certificate_pem(certificate: x509.Certificate) -> bytes:
    return certificate.public_bytes(serialization.Encoding.PEM)


def key_pem(key: Any, password: bytes | None = None, *, traditional: bool = False) -> bytes:
    """Der Schlüssel als PEM; mit ``password`` verschlüsselt (PKCS#8, oder wie früher mit Proc-Type)."""
    form = (
        serialization.PrivateFormat.TraditionalOpenSSL if traditional else serialization.PrivateFormat.PKCS8
    )
    encryption: serialization.KeySerializationEncryption = (
        serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
    )
    return key.private_bytes(serialization.Encoding.PEM, form, encryption)


def write_pair(
    folder: Path, certificate: x509.Certificate, key: Any, *, name: str = "pi", chain: bytes = b""
) -> tuple[Path, Path]:
    """Legt Zertifikat (mit ``chain`` dahinter) und Schlüssel als ``<name>.crt`` und ``<name>.key`` ab."""
    folder.mkdir(parents=True, exist_ok=True)
    crt, secret = folder / f"{name}.crt", folder / f"{name}.key"
    crt.write_bytes(certificate_pem(certificate) + chain)
    secret.write_bytes(key_pem(key))
    return crt, secret
