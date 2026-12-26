/**
 * Was ein Raspberry Pi beim Koppeln schickt (docs/sync-protokoll.md, 11.8), ohne Pi, und ein Zertifikat, mit dem ein
 * Druckdienst hier HTTPS spricht.
 *
 * Den Zertifikatsantrag erzeugt auf dem Pi openssl; hier übernimmt das `cryptography` aus der
 * Umgebung des Servers (dasselbe Python, das die Tests ohnehin brauchen). Der Schlüssel zum Antrag bleibt im
 * Prozess und wird nirgends gespeichert.
 */
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import tls from "node:tls";

import { pythonPath } from "./server";

const CSR_SCRIPT = [
  "import sys",
  "from cryptography import x509",
  "from cryptography.hazmat.primitives import hashes, serialization",
  "from cryptography.hazmat.primitives.asymmetric import ec",
  "from cryptography.x509.oid import NameOID",
  "key = ec.generate_private_key(ec.SECP256R1())",
  "name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, sys.argv[1])])",
  "csr = x509.CertificateSigningRequestBuilder().subject_name(name).sign(key, hashes.SHA256())",
  "sys.stdout.write(csr.public_bytes(serialization.Encoding.PEM).decode())",
].join("\n");

const CERTIFICATE_SCRIPT = [
  "import datetime, ipaddress, sys",
  "from pathlib import Path",
  "from cryptography import x509",
  "from cryptography.hazmat.primitives import hashes, serialization",
  "from cryptography.hazmat.primitives.asymmetric import ec",
  "from cryptography.x509.oid import NameOID",
  "key = ec.generate_private_key(ec.SECP256R1())",
  "name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Stowly-Test')])",
  "now = datetime.datetime.now(datetime.UTC)",
  "address = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))])",
  "builder = x509.CertificateBuilder(name, name, key.public_key(), x509.random_serial_number(), now - datetime.timedelta(days=1), now + datetime.timedelta(days=365))",
  "certificate = builder.add_extension(address, critical=False).sign(key, hashes.SHA256())",
  "folder = Path(sys.argv[1])",
  "(folder / 'pi.crt').write_bytes(certificate.public_bytes(serialization.Encoding.PEM))",
  "(folder / 'pi.key').write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))",
].join("\n");

/** Ein Zertifikatsantrag (PEM) mit einem frischen Schlüssel auf P-256. */
export function makeCsr(hostname = "stowly-pi"): string {
  const result = spawnSync(pythonPath(), ["-I", "-c", CSR_SCRIPT, hostname], { encoding: "utf-8", windowsHide: true });
  if (result.status !== 0 || !result.stdout.includes("BEGIN CERTIFICATE REQUEST")) {
    throw new Error(`Der Zertifikatsantrag ließ sich nicht erzeugen: ${result.stderr}`);
  }
  return result.stdout;
}

/**
 * Legt ein selbst ausgestelltes Zertifikat für 127.0.0.1 mit frischem Schlüssel in ein Verzeichnis, als `pi.crt` und
 * `pi.key`. `fetch` traut ihm danach in diesem Prozess, also nur in der einen Testdatei (ab Node 22.19 oder 24.5).
 */
export function makeCertificate(directory: string): void {
  const result = spawnSync(pythonPath(), ["-I", "-c", CERTIFICATE_SCRIPT, directory], { encoding: "utf-8", windowsHide: true });
  if (result.status !== 0) {
    throw new Error(`Das Zertifikat ließ sich nicht erzeugen: ${result.stderr}`);
  }
  tls.setDefaultCACertificates([...tls.getCACertificates("default"), readFileSync(join(directory, "pi.crt"), "utf8")]);
}
