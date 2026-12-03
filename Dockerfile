# Stowly: ein Container, ein Prozess. Er liefert die Schnittstelle (/api), den Druckdienst (/print)
# und die gebaute Web-App: über HTTP auf Port 8010 und über HTTPS auf Port 8443, mit einer eigenen
# Zertifizierungsstelle in /data/tls (docs/integrationen.md, Abschnitt 11). Ein Reverse Proxy davor
# geht weiter, ist aber nicht mehr nötig. Dazu liegt das Paket für den Raspberry Pi bei
# (/api/pi/bundle.tar.gz), und aus demselben Image läuft auch der Updater-Container
# (python -m stowly.updater, docs/integrationen.md, 10.7).
#
# Gebaut wird das Image in GitHub Actions, für linux/amd64: bei jedem Push (.github/workflows/tests.yml)
# und für ein Release (release.yml). Dort prüft es jedes Mal der Image-Test (scripts/image_smoke.py),
# im Release, bevor es hochgeladen wird. Die Prüfliste steht in docs/pruefliste.md.

# ---------------------------------------------------------------- Web-App bauen
FROM node:26-slim AS web

WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY web/ ./
RUN npm run build

# ---------------------------------------------------------------- Paket für den Raspberry Pi
# pi/ und der Druckdienst aus print/ als immer gleiches tar.gz (server/stowly/pi_bundle.py, nur
# Standardbibliothek, ohne installiertes Stowly). Der Server liefert es aus /app/pi-bundle.tar.gz aus
# (docs/sync-protokoll.md, 11.8).
FROM python:3.12-slim AS pi-bundle

COPY pi/ /src/pi/
COPY print/pyproject.toml print/requirements-brother.txt /src/print/
COPY print/stowly_print/ /src/print/stowly_print/
COPY server/stowly/pi_bundle.py /build/pi_bundle.py
RUN python -I /build/pi_bundle.py /src /out/pi-bundle.tar.gz

# ---------------------------------------------------------------- Server
# Das Image setzt keine Umgebungsvariable, es hat keine ENV-Zeile: Adresse, Ports und Ordner stehen im
# Code (server/stowly/config.py), und ein Container zeigt unter „Umgebung" nur, was das Basis-Image
# mitbringt. Was allein der Bau braucht, ist ein ARG: Es gilt für die RUN-Zeilen nach ihm in dieser Stufe
# und steht in keinem Container.
FROM python:3.12-slim

# Für den Druck: die Schriften der Etiketten als Rückfall (DejaVu; der Druckdienst bringt sie in
# seinem Paket selbst mit, docs/etiketten.md 3.4) und libusb für einen Brother-Drucker am USB des
# Servers. Den gibt es nur mit einem selbst gebauten Image (docs/betrieb.md, Abschnitt 12 und 14.3).
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core libusb-1.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Python-Pakete: Jede Datei, die von PyPI kommt, ist auf Version und Prüfsumme festgelegt, und
# nichts wird aufgelöst (docs/betrieb.md, Abschnitt 9.1):
#  1. alle Abhängigkeiten aus server/requirements.lock, nur fertige Wheels, dazu setuptools,
#  2. Druckdienst und Server aus dem Quelltext, gebaut mit diesem setuptools, ohne PyPI,
#  3. die Brother-Bibliothek (print/requirements-brother.txt; GPL-3.0, nur im Treiber-Modul
#     geladen), nur mit STOWLY_BROTHER=1 (Vorgabe). packbits gibt es nur als Quellpaket; auch das
#     baut dieses setuptools. Das öffentliche Image aus GitHub Actions entsteht mit
#     STOWLY_BROTHER=0 und enthält so nichts unter der GPL: Ein Brother-Drucker am Server meldet
#     dort "config"; wer einen braucht, baut das Image selbst (docs/betrieb.md, Abschnitt 14.5).
# setuptools braucht nur der Bau. pip check bricht ab, wenn danach eine Abhängigkeit fehlt.
# Installiert wird nach site-packages; die Quellen bleiben nicht im Image. Seit Stufe 2 sind darunter
# cryptography mit cffi (Web-Push, seit 0.3.0 auch die CA), pyrage (Sicherungen im Format age) und
# tzdata (Zeitzonen, denn das schlanke Image bringt keine eigenen mit): alle als fertige Wheels, ohne
# Compiler im Image. Die beiden Schalter für pip gelten nur für diesen Bau: kein Zwischenspeicher im
# Image, keine Frage nach einer neueren Version von pip.
ARG PIP_NO_CACHE_DIR=1
ARG PIP_DISABLE_PIP_VERSION_CHECK=1
ARG STOWLY_BROTHER=1
COPY print/ /src/print/
COPY server/ /src/server/
RUN pip install --no-deps --require-hashes --only-binary=:all: -r /src/server/requirements.lock \
    && pip install --no-deps --no-build-isolation --no-index /src/print /src/server \
    && if [ "$STOWLY_BROTHER" = "1" ]; then \
         pip install --no-deps --no-build-isolation --require-hashes -r /src/print/requirements-brother.txt; \
       fi \
    && pip uninstall --yes setuptools \
    && pip check \
    && rm -rf /src

# Die gebaute Web-App und das Paket für den Raspberry Pi, genau dort, wo der Server sie sucht: /app/web
# und /app/pi-bundle.tar.gz stehen fest im Code.
WORKDIR /app
COPY --from=web /src/web/dist ./web
COPY --from=pi-bundle /out/pi-bundle.tar.gz ./pi-bundle.tar.gz

# Eigener Benutzer ohne Rechte; Datenbank, Auftragsspeicher, Etikett-Bilder und die CA liegen im
# Volume /data (/data/stowly.sqlite3, /data/print/, /data/tls/). Den Ordner der automatischen
# Sicherungen (/backups) legt das Image absichtlich nicht an: Bindet die Compose-Datei oder DSM dort
# einen Ordner ein, den uid 10001 beschreiben darf, gehen die Sicherungen dorthin; sonst nach
# /data/backups im Volume, nie in den Container selbst (docs/plan-einrichtung-b.md, Abschnitt 1). Ein
# Ordner, den DSM über die Oberfläche anlegt, ist für uid 10001 beschreibbar (docs/plan-einrichtung.md,
# Abschnitt 5).
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin stowly \
    && mkdir -p /data \
    && chown stowly:stowly /data
USER stowly

# Fehlt der Installation etwas, etwa die Web-App oder das Paket für den Raspberry Pi, bricht der Bau hier
# ab (Exit-Code 3), statt ein Image zu liefern, das nicht startet: dieselbe Prüfung wie bei jedem Start,
# als der Benutzer, unter dem der Server läuft. Sie startet nichts und braucht keinen Datenordner.
RUN python -m stowly --check

VOLUME ["/data"]
EXPOSE 8010 8443

# Die Probe (server/stowly/healthcheck.py) fragt denselben Endpunkt ab wie die App (docs/sync-protokoll.md,
# 9.5), über HTTP auf Port 8010 und über die eigene Netzadresse des Containers, ohne Netz über 127.0.0.1.
# Ein Server, der nur an 127.0.0.1 lauscht, wird so nicht healthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-m", "stowly.healthcheck"]

CMD ["python", "-m", "stowly"]
