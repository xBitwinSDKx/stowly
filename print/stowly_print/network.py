"""Das WLAN des Pi aus Stowly umschalten: Heim-WLAN oder eigenes WLAN, dazu die Reichweite (seit 0.8.0;
docs/plan-0.8.md, Teil 4).

Der Druckdienst läuft ohne Rechte. Er liest hier nur den Zustand, den der Helfer ``pi/network.sh`` als root
hinterlegt, und legt einen Auftrag ab, den der Helfer ausführt. ``http.py`` nutzt nur diese Schnittstelle:
``control()`` für ``POST /v1/network`` und das Feld ``network`` in ``/v1/health``.

Stand Runde 0: nur die Schnittstelle. ``control()`` liefert überall ``None``, bis der Helfer gebaut ist.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from stowly_print.model import NetworkInfo, NetworkRequest, ServiceError


class NetworkError(Exception):
    """Der Wechsel geht gerade nicht. ``http.py`` antwortet mit ``status`` und dem Fehlerkörper aus ``code``,
    ``message`` (ein deutscher Satz für die App) und ``details`` (``{"reason": …}``: ``not_set_up``,
    ``switching`` oder ``unavailable``)."""

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        status: int = 409,
        code: str = ServiceError.NETWORK_CONFLICT.value,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.details = {"reason": reason, **(details or {})}


@dataclass(frozen=True)
class NetworkAnswer:
    """Was ``NetworkControl.request`` liefert."""

    info: NetworkInfo  # der Zustand danach; switching ist True nur bei einem Wechsel des Modus
    placed: bool  # ein Auftrag liegt für den Helfer bereit (HTTP 202); False = nichts zu tun (HTTP 200)


class NetworkControl(Protocol):
    """Was ``http.py`` vom WLAN braucht."""

    def info(self) -> NetworkInfo:
        """Der Zustand fürs Feld ``network`` von ``/v1/health``: schnell, ohne Rechte, ohne Passwort."""
        ...

    def request(self, wanted: NetworkRequest) -> NetworkAnswer:
        """Legt den Auftrag für den Helfer ab, wenn sich etwas ändert: der Modus, oder die Reichweite (die gilt
        nur im eigenen WLAN, wird aber auch im Heim-WLAN für später gespeichert). Wirft ``NetworkError``."""
        ...


def control() -> NetworkControl | None:
    """Die Steuerung auf diesem Gerät; ``None``, wo es kein Umschalten gibt (kein Pi, Helfer nicht installiert,
    Druckdienst im Server). Dann fehlt ``network`` in ``/v1/health``, und ``POST /v1/network`` antwortet 404."""
    return None
