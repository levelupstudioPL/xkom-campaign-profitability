"""Zaufane certyfikaty: certifi + magazyn systemowy (Windows / Pęk kluczy macOS).

Po co: w sieciach firmowych z inspekcją SSL (Fortinet, Zscaler, Palo Alto…) ruch HTTPS jest podpisywany
certyfikatem firmowym, który IT wgrywa do systemu. Python (requests, httpx) i gRPC (Google Ads, GA4) domyślnie
ufają tylko własnej liście (certifi), więc bez tego połączenia z Google/GitHub/Anthropic padają
z „certificate verify failed”. Budujemy wspólny plik PEM i wskazujemy go wszystkim bibliotekom przez zmienne
środowiskowe — trzeba to zrobić przed utworzeniem pierwszego połączenia.
"""
from __future__ import annotations

import logging
import os
import ssl
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("perfo.certs")

ENV_VARS = ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE", "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH")


def _system_pems() -> list[str]:
    pems: list[str] = []
    if sys.platform == "win32":
        for store in ("ROOT", "CA"):
            try:
                for der, enc, _trust in ssl.enum_certificates(store):  # type: ignore[attr-defined]
                    if enc == "x509_asn":
                        pems.append(ssl.DER_cert_to_PEM_cert(der))
            except Exception:  # noqa: BLE001
                log.exception("magazyn certyfikatów %s", store)
    elif sys.platform == "darwin":
        keychains = ["/System/Library/Keychains/SystemRootCertificates.keychain", "/Library/Keychains/System.keychain",
                     str(Path.home() / "Library/Keychains/login.keychain-db")]
        for kc in keychains:
            if not Path(kc).exists():
                continue
            try:
                out = subprocess.run(["/usr/bin/security", "find-certificate", "-a", "-p", kc],
                                     capture_output=True, text=True, timeout=30, check=False).stdout
                pems.extend(b + "-----END CERTIFICATE-----\n" for b in out.split("-----END CERTIFICATE-----") if "BEGIN" in b)
            except Exception:  # noqa: BLE001
                log.exception("pęk kluczy %s", kc)
    return pems


def install_bundle(data_dir: Path) -> Path | None:
    """Zapisuje data_dir/ca-bundle.pem (certifi + system) i ustawia zmienne środowiskowe. Zwraca ścieżkę lub None."""
    if os.environ.get("PERFO_SYSTEM_CERTS", "1") == "0":
        return None
    try:
        import certifi
        parts = [Path(certifi.where()).read_text(encoding="utf-8")]
        sys_pems = _system_pems()
        seen: set[str] = set()
        for pem in sys_pems:
            key = "".join(pem.split())
            if key not in seen:
                seen.add(key)
                parts.append(pem.strip() + "\n")
        path = data_dir / "ca-bundle.pem"
        path.write_text("\n".join(parts), encoding="utf-8")
        for var in ENV_VARS:
            os.environ.setdefault(var, str(path))
        log.info("certyfikaty: certifi + %s systemowych → %s", len(seen), path)
        return path
    except Exception:  # noqa: BLE001 — w najgorszym razie zostaje samo certifi
        log.exception("budowa pliku certyfikatów")
        return None
