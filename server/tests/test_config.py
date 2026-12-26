import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pyrage
import pytest
from anthropic_fake import KEY
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from stowly import config, db
from stowly.__main__ import main
from stowly.config import Settings


def test_defaults_point_into_the_checkout_not_the_working_directory(real_place):
    settings = Settings.from_env({})
    repo = Path(__file__).resolve().parents[2]
    assert settings.host == "127.0.0.1"
    assert settings.port == 8010
    assert settings.https_port is None
    assert settings.data_dir == repo / "data"
    assert settings.web_dir == repo / "web" / "dist"
    assert settings.pi_bundle is None  # das Paket für den Pi baut der Server hier selbst
    assert settings.database_path == repo / "data" / "stowly.sqlite3"
    assert settings.dev is False
    assert settings.off_enabled is True
    assert settings.off_url == "https://world.openfoodfacts.org"
    assert settings.recall_url == "https://www.lebensmittelwarnung.de"


def test_no_test_reaches_a_real_data_folder(monkeypatch):
    """Das Sicherheitsnetz der Tests (conftest.py, ``never_real_data``): Ohne eigenen Datenordner zeigt der Ort
    weder nach data/ im Repository noch nach /data, dem Ort des Images, und ``db.connect`` öffnet dort nichts."""
    repo = Path(__file__).resolve().parents[2]
    real_folders = (repo / "data", Path("/data"))
    assert Settings.from_env({}).data_dir not in real_folders
    monkeypatch.setattr(config, "_in_source_checkout", lambda: False)
    assert Settings.from_env({}).data_dir not in real_folders
    for folder in real_folders:
        with pytest.raises(pytest.fail.Exception, match="echte Datenbank"):
            db.connect(folder / "stowly.sqlite3")


def test_arguments_move_the_place_and_the_environment_gives_the_rest():
    settings = Settings.from_env(
        {
            "STOWLY_OFF_ENABLED": "nein",
            "STOWLY_LOG_LEVEL": "WARNING",
        },
        dev=True,
        host="0.0.0.0",
        port=9000,
        https_port=9443,
        data_dir=Path("/data"),
        web_dir=Path("/app/web"),
        off_url="http://127.0.0.1:1/",
    )
    assert settings.host == "0.0.0.0"
    assert (settings.port, settings.https_port) == (9000, 9443)
    assert settings.data_dir == Path("/data")
    assert settings.web_dir == Path("/app/web")
    assert settings.dev is True
    assert settings.off_enabled is False
    assert settings.off_url == "http://127.0.0.1:1"
    assert settings.log_level == "warning"
    assert settings.update_dir == Path("/data") / "update"
    assert settings.recalls_dir == Path("/data") / "recalls"


def test_the_settings_know_no_password():
    """Das Passwort steht nur als Hash in der Datenbank (auth.py); der Entwicklungsmodus legt seines dort an
    (app.create_dev_password, test_auth.py)."""
    names = {field.name for field in dataclasses.fields(Settings)}
    assert not any("password" in name for name in names)
    for dev in (False, True):
        settings = Settings.from_env({"STOWLY_PASSWORD": "eigenes"}, dev=dev)
        assert "eigenes" not in repr(settings)
    # Keine Variable schaltet den Entwicklungsmodus ein, nur das Argument --dev.
    assert Settings.from_env({"STOWLY_DEV": "1"}).dev is False


@pytest.mark.parametrize(
    "env",
    [
        {"STOWLY_OFF_ENABLED": "2"},
        {"STOWLY_OFF_ENABLED": "vielleicht"},
        {"STOWLY_LOG_LEVEL": "laut"},
        {"STOWLY_LOG_LEVEL": "0"},
    ],
)
def test_invalid_values_are_reported(env):
    with pytest.raises(ValueError, match="STOWLY_"):
        Settings.from_env(env)


def test_open_food_facts_has_one_address_and_log_levels_ignore_case():
    # Die Adresse steht fest; nur ein Test im Entwicklungsmodus nennt einen Ersatz (--off-url).
    assert Settings.from_env({"STOWLY_OFF_URL": "http://127.0.0.1:9"}).off_url == (
        "https://world.openfoodfacts.org"
    )
    assert Settings.from_env({}, dev=True, off_url="http://127.0.0.1:9").off_url == "http://127.0.0.1:9"
    assert not hasattr(Settings.from_env({"STOWLY_OFF_CONTACT": "betreiber@example.org"}), "off_contact")
    assert Settings.from_env({"STOWLY_LOG_LEVEL": "Trace"}).log_level == "trace"


def test_recalls_come_from_the_portal_and_in_development_only_from_a_stand_in():
    """``None`` heißt: Der Server prüft keine Rückrufe (recalls.py). So ruft weder ein Test noch die Arbeit am
    Code je das Portal ab, und ``STOWLY_OFF_ENABLED=0`` schaltet jede Abfrage nach außen ab."""
    stand_in, off = "http://127.0.0.1:9", {"STOWLY_OFF_ENABLED": "0"}
    assert Settings.from_env({}).recall_url == config.RECALL_URL
    assert Settings.from_env(off).recall_url is None
    assert Settings.from_env({}, dev=True).recall_url is None
    assert Settings.from_env({}, dev=True, recall_url=stand_in).recall_url == stand_in
    assert Settings.from_env(off, dev=True, recall_url=stand_in).recall_url is None
    # Ein falsches Argument fällt auch dann auf, wenn es gerade nichts bewirkt.
    with pytest.raises(ValueError, match="--recall-url"):
        Settings.from_env(off, recall_url=stand_in)


# --- Stufe 2: Zeitzone, Sicherung, Home Assistant, Sensor, Push (docs/integrationen.md, 7) -------


def age_key() -> str:
    return str(pyrage.x25519.Identity.generate().to_public())


def ca_file(path: Path) -> Path:
    """Eine kleine, selbst signierte Zertifizierungsstelle als PEM-Datei."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stowly Test-CA")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return path


def test_stage_2_defaults():
    settings = Settings.from_env({}, dev=False)
    assert settings.timezone == "Europe/Berlin"
    assert settings.tz == ZoneInfo("Europe/Berlin")
    assert settings.ha_ca is None


def test_what_belongs_to_the_app_is_not_in_the_settings():
    """Kontakt für Push, Schlüssel und Uhrzeit der Sicherung, der Schalter für Updates, die Verbindung zu
    Home Assistant samt Sensor-Token und der API-Schlüssel von Anthropic stehen in der Datenbank und im
    Speicher für Tokens (serverconfig.py, haconfig.py, aiconfig.py); die Einstellungen kennen sie nicht, und
    die Umgebung setzt sie nicht. So steht auch kein Geheimnis in den Einstellungen."""
    names = {field.name for field in dataclasses.fields(Settings)}
    assert not names & {
        "push_contact",
        "update_repo",
        "backup_recipients",
        "backup_time",
        "ha_url",
        "ha_token",
        "ha_todo_entity",
        "ha_summary_token",
        "anthropic_api_key",
    }
    settings = Settings.from_env(
        {
            "STOWLY_PUSH_CONTACT": "mailto:betrieb@example.org",
            "STOWLY_BACKUP_RECIPIENTS": age_key(),
            "STOWLY_BACKUP_TIME": "04:00",
            "STOWLY_UPDATE_REPO": "beispiel/stowly",
            "STOWLY_HA_URL": "http://ha.example:8123",
            "STOWLY_HA_TOKEN": "ha-token-geheim",
            "STOWLY_HA_TODO_ENTITY": "todo.einkaufsliste",
            "STOWLY_HA_SUMMARY_TOKEN": "s" * 40,
            "STOWLY_ANTHROPIC_API_KEY": KEY,
        }
    )
    assert settings == Settings.from_env({})
    for secret in ("ha-token-geheim", "s" * 40, KEY):
        assert secret not in repr(settings)


@pytest.mark.parametrize("name", ["UTC", "Europe/Berlin", "America/New_York", "Pacific/Kiritimati"])
def test_known_timezones(name):
    assert Settings.from_env({"STOWLY_TIMEZONE": f" {name} "}).timezone == name


@pytest.mark.parametrize(
    "name", ["Mars/Olympus", "europe/berlin", "Europe", "../etc/passwd", "Europe/Berlin/x"]
)
def test_unknown_timezones_are_a_configuration_error(name):
    with pytest.raises(ValueError, match="STOWLY_TIMEZONE"):
        Settings.from_env({"STOWLY_TIMEZONE": name})


def test_the_ca_for_home_assistant_comes_from_the_environment(tmp_path):
    ca = ca_file(tmp_path / "ca.pem")
    assert Settings.from_env({"STOWLY_HA_CA": f" {ca} "}).ha_ca == ca


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://192.168.1.20:8123/", "https://192.168.1.20:8123"),  # ein / am Ende fällt weg
        ("http://ha.example", "http://ha.example"),
        ("http://[fd00::20]:8123", "http://[fd00::20]:8123"),
    ],
)
def test_home_assistant_addresses(url, expected):
    """Die Grundform einer Adresse aus der App (``haconfig.check_url`` prüft danach noch die Ziele)."""
    assert config.normalize_ha_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "192.168.1.20:8123",
        "ftp://ha.example",
        "http://ha.example/api",
        "http://ha.example?x=1",
        "http://ha.example#top",
        "http://benutzer:geheim@ha.example",
        "http://",
        "http://ha.example:99999",
        "http://ha.example:0",
        "http://ha example",
    ],
)
def test_invalid_home_assistant_addresses(url):
    assert config.normalize_ha_url(url) is None


@pytest.mark.parametrize(
    "entity", ["todo.Einkauf", "sensor.einkauf", "todo.", "todo.einkauf liste", "einkauf"]
)
def test_invalid_todo_entities(entity):
    assert config.HA_TODO_ENTITY.fullmatch(entity) is None


def test_the_ca_must_be_a_readable_pem_file(tmp_path):
    with pytest.raises(ValueError, match="STOWLY_HA_CA: Die Datei lässt sich nicht lesen"):
        Settings.from_env({"STOWLY_HA_CA": str(tmp_path / "fehlt.pem")})
    with pytest.raises(ValueError, match="STOWLY_HA_CA"):
        Settings.from_env({"STOWLY_HA_CA": str(tmp_path)})  # ein Ordner
    garbage = tmp_path / "kaputt.pem"
    garbage.write_text("kein Zertifikat", encoding="utf-8")
    with pytest.raises(ValueError, match="kein Zertifikat im Format PEM"):
        Settings.from_env({"STOWLY_HA_CA": str(garbage)})


@pytest.mark.parametrize("contact", ["mailto:betrieb@example.org", "https://stowly.example/kontakt"])
def test_push_contacts(contact):
    """Die Prüfung des Kontakts aus der App (serverconfig.change, test_server_config.py)."""
    assert config.push_contact_valid(contact) is True


@pytest.mark.parametrize(
    "contact",
    [
        "betrieb@example.org",
        "mailto:",
        "mailto:betrieb",
        "mailto:betrieb@example",
        "mailto:a b@example.org",
        "http://example.org",
        "https://",
        "https://benutzer:geheim@example.org",
        "MAILTO:betrieb@example.org",
    ],
)
def test_invalid_push_contacts(contact):
    assert config.push_contact_valid(contact) is False


def test_a_configuration_error_ends_the_start_with_exit_code_2(monkeypatch, capsys, tmp_path):
    arguments = ["--data-dir", str(tmp_path / "daten")]
    monkeypatch.setenv("STOWLY_HA_CA", str(tmp_path / "geheimer-ordner" / "ca.pem"))
    assert main(arguments) == 2
    error = capsys.readouterr().err
    assert "Konfigurationsfehler: STOWLY_HA_CA" in error
    assert "geheimer-ordner" not in error
    assert not (tmp_path / "daten").exists()  # nichts angelegt

    monkeypatch.delenv("STOWLY_HA_CA")
    monkeypatch.setenv("STOWLY_TIMEZONE", "Mars/Olympus")
    assert main(arguments) == 2
    error = capsys.readouterr().err
    assert "Konfigurationsfehler: STOWLY_TIMEZONE" in error and "Olympus" not in error
