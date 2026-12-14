"""Zertifikat und Schlüssel für HTTPS prüfen und beschreiben, nur mit der Standardbibliothek (seit 0.8.0;
docs/plan-0.8.md, Teil 1).

Gebraucht von ``serve`` (Start, ``/v1/health``), ``pair``, ``selftest`` und ``cert``. ``pair --start`` läuft mit
dem python3 des Systems, bevor ein Paket installiert ist, und das Paket hat ohnehin kein ``cryptography``.

X.509 liest ``ssl._ssl._test_decode_cert``. Das ist privat, aber seit vielen Versionen da; CPython prüft damit
in seinen eigenen Tests, wie es Zertifikate liest. Es liest im Prozess, ohne Unterprozess bei jedem Start, und
liefert Aussteller, Ablauf und Namen schon zerlegt und als Unicode. Fehlt es in einer künftigen Version oder
scheitert es, liest ``openssl x509 -noout`` dasselbe (pi/install.sh spielt openssl ein, das Koppeln braucht es
ohnehin). Den Zweck (Extended Key Usage) und „CA:TRUE" liefert nur openssl; danach fragt nur ``cert --own``.
"""

import hashlib
import ipaddress
import os
import posixpath
import re
import ssl
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from stowly_print.model import CertificateInfo, CertificateOrigin

Run = Callable[..., subprocess.CompletedProcess]

# So viele Tage vor dem Ablauf warnen der Start, der Selbsttest und cert.
WARN_DAYS = 60
# Diese Orte sieht der Dienst nicht: ProtectHome=yes und PrivateTmp=yes in pi/stowly-print.service.
HIDDEN_FROM_SERVICE = ("/home", "/root", "/run/user", "/tmp", "/var/tmp")
HIDDEN_HINT = " Unter /home, /root und /tmp sieht der Dienst nichts (ProtectHome, PrivateTmp)."

PEM_CERTIFICATE = re.compile(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.S)
PEM_KEY = re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----")
ENCRYPTED_KEY = re.compile(rb"-----BEGIN ENCRYPTED PRIVATE KEY-----|Proc-Type: *4, *ENCRYPTED")

# Wie jeder Grund hier ein ganzer Satz mit Punkt: pair, cert, der Selbsttest und das Journal setzen ihn in
# längere Meldungen, etwa mit „Nichts geändert." dahinter.
PASSWORD = (
    "Der Schlüssel ist mit Kennwort geschützt; der Dienst startet ohne Eingabe und kann ihn nicht öffnen. "
    "Ohne Kennwort ablegen: openssl pkey -in ALT.key -out NEU.key."
)
MISMATCH = "Der Schlüssel passt nicht zum Zertifikat."
OPENSSL_MISSING = "openssl fehlt (Paket openssl)."
# Wie openssl die Zwecke nennt, die für einen Webserver taugen.
SERVER_AUTH = ("TLS Web Server Authentication", "Any Extended Key Usage")

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class TlsProblem(Exception):
    """Zertifikat oder Schlüssel taugt nicht für HTTPS. Die Nachricht nennt den Grund im Klartext."""


class _PasswordAsked(Exception):
    """OpenSSL wollte ein Kennwort: Der Schlüssel ist verschlüsselt."""


def refuse_password() -> bytes:
    """Kennwort-Rückruf für ``load_cert_chain``: bricht sofort ab.

    Ohne ihn fragte OpenSSL im Terminal nach dem Kennwort und hielte den Lauf an. Bei einem Schlüssel ohne
    Kennwort ruft OpenSSL ihn nie.
    """
    raise _PasswordAsked


def _user() -> str:
    """Der Benutzer, mit dem dieser Prozess liest; im Dienst ist das stowly-print."""
    try:
        import pwd

        return pwd.getpwuid(os.geteuid()).pw_name
    except (ImportError, KeyError, AttributeError):
        return "diesen Benutzer"


def path_text(path: Path | str, normpath: Callable[[str], str] = os.path.normpath) -> str:
    """Der Pfadtext, den ``hidden_from_service`` und ``pairing.inside`` vergleichen, ohne Verweisen zu folgen:
    ``normpath``, und genau zwei führende Schrägstriche zählen als einer.

    POSIX lässt offen, was zwei führende Schrägstriche bedeuten. Darum lässt ``normpath`` sie stehen, und pathlib
    nimmt „//" als eigene Wurzel; Linux liest „//etc/stowly-print/tls/pi.crt" aber wie
    „/etc/stowly-print/tls/pi.crt". Unter Windows beginnt mit „//" ein Pfad im Netz: ``ntpath.normpath`` schreibt
    ihn mit Backslashes, und er bleibt, wie er ist.
    """
    text = normpath(os.fspath(path))
    # Drei und mehr fasst normpath schon zu einem zusammen.
    return text[1:] if text.startswith("//") else text


def hidden_from_service(path: Path | str) -> bool:
    """Liegt ``path`` dort, wo der Dienst nichts sieht? Nach dem Pfadtext, wie ihn die Konfiguration nennt."""
    text = path_text(str(path).replace("\\", "/"), posixpath.normpath)
    return any(text == prefix or text.startswith(prefix + "/") for prefix in HIDDEN_FROM_SERVICE)


def read_file(path: Path, what: str) -> bytes:
    """Die ganze Datei; ``TlsProblem`` mit dem Grund im Klartext, wenn sie sich nicht lesen lässt. ``what`` nennt
    sie in der Meldung („Das Zertifikat", „Der Schlüssel")."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        hint = HIDDEN_HINT if hidden_from_service(path) else ""
        raise TlsProblem(f"{what} {path} fehlt.{hint}") from None
    except PermissionError:
        raise TlsProblem(f"{what} {path} ist für {_user()} nicht lesbar.") from None
    except OSError as exc:
        raise TlsProblem(f"{what} {path} ist nicht lesbar ({exc.strerror or exc}).") from None


def check_pair(certificate: Path, key: Path) -> None:
    """Lädt Zertifikat und Schlüssel wie der Dienst beim Start, ohne je nach einem Kennwort zu fragen.

    ``TlsProblem`` mit dem Grund im Klartext statt etwa „[SSL] PEM lib". Den Ablauf prüft das nicht: Der Pi hat
    keine Uhr, die beim Start sicher stimmt.
    """
    chain = read_file(certificate, "Das Zertifikat")
    if not PEM_CERTIFICATE.search(chain):
        swapped = " (Zertifikat und Schlüssel vertauscht?)" if PEM_KEY.search(chain) else ""
        raise TlsProblem(f"{certificate} ist kein Zertifikat im Format PEM{swapped}.")
    secret = read_file(key, "Der Schlüssel")
    if ENCRYPTED_KEY.search(secret):
        raise TlsProblem(PASSWORD)
    if not PEM_KEY.search(secret):
        raise TlsProblem(f"{key} ist kein Schlüssel im Format PEM.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(str(certificate), str(key), password=refuse_password)
    except _PasswordAsked:
        raise TlsProblem(PASSWORD) from None
    except ssl.SSLError as exc:
        if exc.reason == "KEY_VALUES_MISMATCH":
            raise TlsProblem(MISMATCH) from None
        raise TlsProblem(f"Zertifikat oder Schlüssel ist nicht lesbar ({exc.reason or exc}).") from None
    except OSError as exc:
        # Zwischen dem Lesen oben und dem Laden verschwunden oder unlesbar geworden.
        raise TlsProblem(f"Zertifikat oder Schlüssel ist nicht lesbar ({exc.strerror or exc}).") from None


# --- Was ein Zertifikat sagt ---------------------------------------------------------------------


@dataclass(frozen=True)
class CertificateFacts:
    """Was das erste Zertifikat einer Datei über sich sagt (in einer Kette steht das des Pi vorn)."""

    issuer: str | None  # CN des Ausstellers, sonst O
    subject: str | None  # CN
    not_before: datetime | None  # UTC
    not_after: datetime | None  # UTC
    names: tuple[str, ...]  # DNS-Namen aus subjectAltName, klein geschrieben
    addresses: tuple[str, ...]  # IP-Adressen aus subjectAltName, kurz geschrieben

    def days_left(self, now: datetime) -> int | None:
        """Ganze Tage bis zum Ablauf; negativ, wenn es abgelaufen ist."""
        if self.not_after is None:
            return None
        return (self.not_after - now).days

    def expired(self, now: datetime) -> bool:
        return self.not_after is not None and self.not_after <= now


def file_sha256(path: Path) -> str | None:
    """SHA-256 der Datei als Hex; ``None``, wenn sie sich nicht lesen lässt."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _rdn_value(rdns: Any, *keys: str) -> str | None:
    """Der erste Wert zu einem der Schlüssel, in dieser Reihenfolge (etwa CN, sonst O)."""
    found: dict[str, str] = {}
    for rdn in rdns if isinstance(rdns, tuple | list) else ():
        for pair in rdn if isinstance(rdn, tuple | list) else ():
            if (
                isinstance(pair, tuple | list)
                and len(pair) == 2
                and all(isinstance(part, str) for part in pair)
            ):
                found.setdefault(pair[0], pair[1].strip())
    for key in keys:
        if found.get(key):
            return found[key]
    return None


def _cert_time(text: Any) -> datetime | None:
    """Eine Zeit wie „Jan 17 22:11:46 2028 GMT". Ohne ``fromtimestamp``: Das hängt an der time_t der Plattform."""
    if not isinstance(text, str):
        return None
    try:
        return _EPOCH + timedelta(seconds=ssl.cert_time_to_seconds(text))
    except (ValueError, OverflowError):
        return None


def _facts(decoded: Mapping[str, Any]) -> CertificateFacts:
    names: list[str] = []
    addresses: list[str] = []
    for entry in decoded.get("subjectAltName") or ():
        if not isinstance(entry, tuple | list) or len(entry) != 2 or not isinstance(entry[1], str):
            continue
        kind, value = entry
        if kind == "DNS" and value.strip():
            names.append(value.strip().lower())
        elif kind == "IP Address":
            try:
                addresses.append(str(ipaddress.ip_address(value.strip())))
            except ValueError:
                continue
    return CertificateFacts(
        issuer=_rdn_value(decoded.get("issuer"), "commonName", "organizationName"),
        subject=_rdn_value(decoded.get("subject"), "commonName"),
        not_before=_cert_time(decoded.get("notBefore")),
        not_after=_cert_time(decoded.get("notAfter")),
        names=tuple(dict.fromkeys(names)),
        addresses=tuple(dict.fromkeys(addresses)),
    )


def _decode_builtin(path: Path) -> dict[str, Any] | None:
    decode = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if decode is None:
        return None
    try:
        decoded = decode(str(path))
    except (ssl.SSLError, OSError, ValueError, TypeError):
        return None
    return decoded if isinstance(decoded, dict) else None


def parse_openssl_text(text: str) -> dict[str, Any]:
    """Die Ausgabe von ``openssl x509 -noout -issuer -subject -startdate -enddate -ext subjectAltName
    -nameopt multiline,utf8,-esc_msb`` in der Form, die ``_test_decode_cert`` liefert."""
    decoded: dict[str, Any] = {}
    rdns: dict[str, list[tuple[tuple[str, str], ...]]] = {"issuer": [], "subject": []}
    section: str | None = None
    for line in text.splitlines():
        if line.startswith(("issuer=", "subject=")):
            section = line.split("=", 1)[0]
        elif line.startswith(("notBefore=", "notAfter=")):
            name, _, value = line.partition("=")
            decoded[name] = value.strip()
            section = None
        elif line.startswith("X509v3 Subject Alternative Name"):
            section = "san"
        elif line[:1] in (" ", "\t") and section in rdns:
            name, _, value = line.strip().partition("=")
            rdns[section].append(((name.strip(), value.strip()),))
        elif line[:1] in (" ", "\t") and section == "san":
            entries = []
            for item in line.strip().split(", "):
                kind, _, value = item.partition(":")
                if kind in ("DNS", "IP Address"):
                    entries.append((kind, value))
            decoded["subjectAltName"] = tuple(entries)
            section = None
        else:
            section = None
    decoded["issuer"] = tuple(rdns["issuer"])
    decoded["subject"] = tuple(rdns["subject"])
    return decoded


def _decode_openssl(path: Path, run: Run) -> dict[str, Any] | None:
    arguments = ["openssl", "x509", "-in", str(path), "-noout", "-issuer", "-subject", "-startdate"]
    arguments += ["-enddate", "-ext", "subjectAltName", "-nameopt", "multiline,utf8,-esc_msb"]
    try:
        result = run(
            arguments,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 or "notAfter=" not in (result.stdout or ""):
        return None
    return parse_openssl_text(result.stdout)


def read_facts(
    path: Path,
    *,
    run: Run = subprocess.run,
    decode: Callable[[Path], dict[str, Any] | None] = _decode_builtin,
) -> CertificateFacts:
    """Liest das erste Zertifikat der Datei. ``TlsProblem``, wenn es keins ist."""
    data = read_file(path, "Das Zertifikat")
    if not PEM_CERTIFICATE.search(data):
        raise TlsProblem(f"{path} ist kein Zertifikat im Format PEM.")
    decoded = decode(path)
    if decoded is None:
        decoded = _decode_openssl(path, run)
    if decoded is None:
        raise TlsProblem(f"{path} lässt sich nicht als Zertifikat lesen.")
    return _facts(decoded)


def first_certificate_der(path: Path) -> bytes | None:
    """Das erste Zertifikat der Datei als DER, zum Vergleich mit dem, das der Dienst ausliefert."""
    try:
        match = PEM_CERTIFICATE.search(path.read_bytes())
    except OSError:
        return None
    if match is None:
        return None
    try:
        return ssl.PEM_cert_to_DER_cert(match.group(0).decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return None


@dataclass(frozen=True)
class Purpose:
    """Wofür das Zertifikat taugt, laut openssl."""

    server_auth: bool | None  # None: ohne Extended Key Usage, also ohne Einschränkung
    ca: bool  # CA:TRUE: das Zertifikat einer CA, nicht das eines Rechners


def parse_purpose(text: str) -> Purpose:
    """Die Ausgabe von ``openssl x509 -noout -ext extendedKeyUsage,basicConstraints``."""
    usage: list[str] | None = None
    ca = False
    lines = text.splitlines()
    for index, line in enumerate(lines):
        following = lines[index + 1].strip() if index + 1 < len(lines) else ""
        if line.startswith("X509v3 Extended Key Usage"):
            usage = [item.strip() for item in following.split(",")]
        elif line.startswith("X509v3 Basic Constraints"):
            ca = "CA:TRUE" in following
    if usage is None:
        return Purpose(server_auth=None, ca=ca)
    return Purpose(server_auth=any(item in SERVER_AUTH for item in usage), ca=ca)


def read_purpose(path: Path, *, run: Run = subprocess.run) -> Purpose:
    """Zweck und CA-Merkmal des ersten Zertifikats; ``TlsProblem``, wenn openssl fehlt oder es nicht liest."""
    arguments = ["openssl", "x509", "-in", str(path), "-noout", "-ext", "extendedKeyUsage,basicConstraints"]
    try:
        result = run(
            arguments,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except FileNotFoundError:
        raise TlsProblem(OPENSSL_MISSING) from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise TlsProblem(f"openssl lief nicht ({exc}).") from None
    if result.returncode != 0:
        raise TlsProblem(f"openssl kann {path} nicht als Zertifikat lesen.")
    return parse_purpose(result.stdout or "")


# --- Adressen der App ----------------------------------------------------------------------------


def _name_matches(pattern: str, host: str) -> bool:
    pattern, host = pattern.lower().rstrip("."), host.lower().rstrip(".")
    if pattern.startswith("*."):
        # Wie ein Browser: Der Stern steht für genau einen Namensteil ganz links.
        head, _, rest = host.partition(".")
        return bool(head) and rest == pattern[2:]
    return pattern == host


def covers(facts: CertificateFacts, url: str) -> bool:
    """Deckt das Zertifikat den Rechner dieser Adresse? Wie ein Browser: nur subjectAltName, nicht der CN."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return False
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return any(_name_matches(pattern, host) for pattern in facts.names)
    return str(address) in facts.addresses


def secure_urls(urls: Sequence[str]) -> list[str]:
    """Die https-Adressen der App: Nur für die zählt das Zertifikat."""
    return [url for url in urls if url.lower().startswith("https://")]


# --- Herkunft ------------------------------------------------------------------------------------


def parse_time(text: Any) -> datetime | None:
    """Ein Zeitstempel wie in ``pairing.json`` („2029-02-19T10:00:00.000Z"), in UTC."""
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def format_time(moment: datetime) -> str:
    """Ein Zeitpunkt wie die Zeitstempel von Stowly: ISO 8601 in UTC, mit Millisekunden."""
    utc = moment.astimezone(UTC)
    return (
        f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}"
        f"T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}.{utc.microsecond // 1000:03d}Z"
    )


def from_last_pairing(certificate: Path, state: Mapping[str, Any] | None) -> bool:
    """Stammt die Datei vom letzten Koppeln? Nach dem Inhalt, nicht nach dem Ort (``CertificateOrigin``).

    Seit 0.8.0 hält ``pairing.json`` ihre SHA-256 fest. Bei einer aus 0.7.x zählt der Ablauf, den sie nennt; ohne
    ``pairing.json`` stammt keine Datei vom Koppeln.
    """
    if state is None:
        return False
    recorded = state.get("certificate_sha256")
    if isinstance(recorded, str):
        return file_sha256(certificate) == recorded.strip().lower()
    stated = parse_time(state.get("not_after"))
    if stated is None:
        return False
    try:
        facts = read_facts(certificate)
    except TlsProblem:
        return False
    # Stowly nennt den Ablauf in Millisekunden, das Zertifikat in Sekunden.
    return facts.not_after is not None and abs(facts.not_after - stated) <= timedelta(seconds=1)


def inspect(
    certificate: Path, state: Mapping[str, Any] | None
) -> tuple[CertificateInfo, CertificateFacts | None]:
    """Herkunft, Aussteller und Ablauf für ``/v1/health``, dazu alles, was sich lesen ließ."""
    origin = CertificateOrigin.STOWLY if from_last_pairing(certificate, state) else CertificateOrigin.OWN
    try:
        facts: CertificateFacts | None = read_facts(certificate)
    except TlsProblem:
        facts = None
    info = CertificateInfo(
        origin=origin,
        issuer=facts.issuer if facts is not None else None,
        not_after=format_time(facts.not_after) if facts is not None and facts.not_after is not None else None,
    )
    return info, facts
