"""Gemeinsames der Tests zum WLAN des Pi (``test_access_point.py``, ``test_network.py``,
``test_pi_network_scripts.py``; seit 0.8.0).

Die Zertifikate stellt ``cryptography`` aus (wie in ``test_pairing.py``); fehlt es, überspringen die Tests,
die eins brauchen. Alle Adressen sind die Beispieladressen der Doku.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import stat
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

PI = "192.168.1.20"
SERVER = "192.168.1.10"
DEVICE = "192.168.1.60"
OLD_AP = "10.71.83.1"


def make_certificate(path: Path, ips: Iterable[str], dns: Iterable[str] = ("stowly-drucker.local",)) -> Path:
    """Ein selbst signiertes Zertifikat mit diesen Adressen in ``subjectAltName``, als PEM."""
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stowly Drucker")])
    now = datetime.now(UTC)
    names: list[x509.GeneralName] = [x509.DNSName(entry) for entry in dns]
    names += [x509.IPAddress(ipaddress.ip_address(entry)) for entry in ips]
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .sign(key, hashes.SHA256())
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return path


@contextlib.contextmanager
def undeletable(path: Path) -> Iterator[None]:
    """Solange lässt sich ``path`` lesen, aber nicht löschen: Unter POSIX liegt das am Ordner, unter Windows an der
    Datei selbst."""
    if os.name == "posix" and os.geteuid() == 0:
        pytest.skip("root löscht auch aus einem schreibgeschützten Ordner")
    locked, mode = (path.parent, 0o500) if os.name == "posix" else (path, stat.S_IREAD)
    before = stat.S_IMODE(locked.stat().st_mode)
    locked.chmod(mode)
    try:
        yield
    finally:
        locked.chmod(before)


def ip_json(**interfaces: str | None) -> str:
    """Eine Ausgabe wie ``ip -j -4 addr``: Schnittstelle = "Adresse/Präfix" oder None (ohne Adresse)."""
    entries = [
        {
            "ifindex": 1,
            "ifname": "lo",
            "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}],
        }
    ]
    for index, (name, address) in enumerate(interfaces.items(), start=2):
        info = []
        if address:
            local, prefix = address.split("/")
            info.append({"family": "inet", "local": local, "prefixlen": int(prefix), "label": name})
        entries.append({"ifindex": index, "ifname": name, "addr_info": info})
    return json.dumps(entries)


HOSTAPD_07 = """# Stowly-Access-Point, geschrieben von pi/access-point.sh
interface=wlan0
driver=nl80211
ssid=Stowly-Keller
utf8_ssid=0
country_code=DE
ieee80211d=1
hw_mode=g
channel=11
wmm_enabled=1
auth_algs=1
ignore_broadcast_ssid=0
wpa=2
wpa_key_mgmt=WPA-PSK
wpa_pairwise=CCMP
rsn_pairwise=CCMP
wpa_passphrase=geheim-und-lang-genug
"""


def address_unit_07(address: str = "10.71.83.1/24") -> str:
    return (
        "[Unit]\nDescription=Stowly: feste Adresse des Access Points\n\n[Service]\nType=oneshot\n"
        f"ExecStart=/usr/sbin/ip address replace {address} dev wlan0\nRemainAfterExit=yes\n\n"
        "[Install]\nWantedBy=multi-user.target\n"
    )
