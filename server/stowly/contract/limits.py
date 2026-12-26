"""Eingabegrenzen des Vertrags an einer Stelle.

Die Modelle (``entities.py``, ``commands.py``, ``api.py``) lesen ihre Grenzen von hier, und
der Export schreibt sie als ``LIMITS`` nach ``web/src/contract/api.gen.ts``. Dort prüfen
der Kern der Web-App und die Attrappe ihre Eingaben mit denselben Zahlen
(``web/src/contract/input.ts``), bevor ein Befehl entsteht: Was die App annimmt, lehnt
der Server nicht als ``invalid`` ab.

Alle Werte sind Obergrenzen: Zeichen bei Texten, Anzahl bei Listen, Tage bei Fristen, Abrufe je
Minute bei der Bremse der Lese-Schnittstelle. Einzige Ausnahme ist ``password_min``, die Mindestlänge
eines neuen Haushalts-Passworts.
"""

from types import MappingProxyType
from typing import Final

LIMITS: Final = MappingProxyType(
    {
        "product_name": 120,
        "brand": 80,
        "quantity": 40,
        "zone_name": 60,
        "icon": 32,
        "color": 16,
        "printer_name": 60,
        "device_name": 60,
        "password": 200,
        "barcodes": 20,  # Barcodes je Produkt
        "warn_days": 3650,  # Vorlaufzeit der MHD-Warnung, 0 bis …
        "retention_days": 3650,  # Aufbewahrung der Lösch-Historie, 1 bis …
        "printer_model": 40,
        "printer_address": 200,
        "printer_media": 40,
        "printer_urls": 4,  # Adressen je direktem Drucker, 1 bis …
        "printer_url": 200,
        "printer_token": 200,
        "printer_queue": 60,  # Name des Druckers im Druckdienst
        "min_stock": 999,  # Mindestbestand eines Produkts in Packungen, 1 bis …
        "shopping_text": 120,  # freier Text eines Eintrags der Einkaufsliste
        "shopping_quantity": 999,  # Menge eines Eintrags der Einkaufsliste, 1 bis …
        "push_endpoint": 1024,  # Adresse eines Push-Abos beim Push-Dienst
        "push_origin": 200,  # Ursprung der App (location.origin) beim Anmelden für Push
        # Seit der Einrichtung (docs/sync-protokoll.md, 11.6 bis 11.8):
        "password_min": 8,  # Mindestlänge eines neuen Haushalts-Passworts (Untergrenze)
        "setup_address": 253,  # eine Adresse fürs Zertifikat des Servers: IP oder Name
        "setup_addresses": 10,  # Adressen im Zertifikat des Servers
        "push_contact": 200,  # Kontakt für die Push-Dienste (mailto: oder https)
        # Seit Stufe B der Einrichtung (docs/plan-einrichtung-b.md):
        "backup_recipient": 100,  # ein öffentlicher age-Schlüssel (age1…, 62 Zeichen)
        "backup_recipients": 10,  # öffentliche Schlüssel der Sicherung aus der App
        "backup_files_listed": 50,  # Sicherungen im Ordner, die der Status nennt (neueste zuerst)
        "restore_identity": 4096,  # Text mit dem geheimen age-Schlüssel (Zeilen mit # zählen nicht)
        "ha_url": 200,  # Adresse von Home Assistant
        "ha_token": 2000,  # Zugangs-Token von Home Assistant (ein JWT, meist um 180 Zeichen)
        # Seit 0.5.0 (docs/plan-0.5.md):
        "label_text": 40,  # eigener Text auf einem Etikett (Feld text der Gestaltung)
        # Seit 0.6.0 (docs/plan-0.6.md):
        "ai_key": 300,  # API-Schlüssel von Anthropic (sk-ant-…, heute um 108 Zeichen)
        "cook_wish": 200,  # Wunsch zu den KI-Vorschlägen („vegetarisch, schnell, für 2“)
        "cook_focus": 5,  # gewählte Zutaten (Produkte), auf die die KI-Vorschläge setzen sollen
        # Seit 0.8.0 (docs/plan-0.8.md):
        "read_token_name": 60,  # Name eines Lese-Zugangs für andere Programme („Homepage“)
        "read_tokens": 20,  # Lese-Zugänge des Haushalts, beide Arten zusammen, 1 bis …
        "read_rate_per_min": 60,  # Abrufe der Lese-Schnittstelle je Minute und Zugang, darüber 429
        "read_expiring_max": 500,  # Einträge in GET /api/read/v1/expiring, darüber truncated
        "read_calendar_max": 1000,  # Termine im Kalender-Abo, die spätesten fallen weg
        # Seit 0.9.0 (docs/plan-0.9.md):
        "recall_hits": 20,  # Hinweise auf Rückrufe in einer Antwort des Abgleichs
        "recall_packages": 500,  # Packungen je Hinweis und je recall.dismiss
        "recall_title": 200,  # Titel einer Meldung
        "recall_text": 500,  # je Angabe einer Meldung: Grund, Hersteller, MHD, Charge
    }
)
