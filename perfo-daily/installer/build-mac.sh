#!/usr/bin/env bash
# Buduje obraz dysku macOS: release/PerfoDaily-<wersja>-mac-<arch>.dmg
# Zawartość: "Perfo Daily.app" (Electron) + "Perfo Daily Server.app" (PyInstaller) + skrót do Applications + instrukcja.
# Wymagania: Python 3.11+, Node 20+, Xcode Command Line Tools. Uruchomienie z katalogu perfo-daily: bash installer/build-mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="${VERSION:-$(node -p "require('./desktop/package.json').version")}"
ARCH="$(uname -m)"; [ "$ARCH" = "x86_64" ] && ARCH="x64"
echo "== Perfo Daily $VERSION ($ARCH) — build macOS"

echo "== 1/5 ikony"; python3 installer/branding/make_icons.py
echo "== 2/5 frontend"; (cd frontend && npm ci && npm run build)
echo "== 3/5 serwer (PyInstaller)"
rm -rf dist build/pyinstaller
pyinstaller installer/perfo-server.spec --noconfirm --distpath dist --workpath build/pyinstaller
[ -d "dist/Perfo Daily Server.app" ] || { echo "brak Perfo Daily Server.app"; exit 1; }
echo "== 4/5 aplikacja (Electron)"
(cd desktop && npm ci && npx electron-builder --mac --dir)
APP_DIR="$(find desktop/release -maxdepth 2 -name 'Perfo Daily.app' | head -1)"
[ -n "$APP_DIR" ] || { echo "brak Perfo Daily.app"; exit 1; }
# aplikacja na komputerze serwera łączy się z nim bez pytania o adres
printf '{"serverUrl": "http://127.0.0.1:8000", "minimizeToTray": true, "openAtLogin": true}' > "$APP_DIR/Contents/Resources/default-config.json"
# podpis ad-hoc (bez certyfikatu Apple): wymagany na Apple Silicon; Gatekeeper pokaże ostrzeżenie — patrz instrukcja
codesign --force --deep --sign - "dist/Perfo Daily Server.app"
codesign --force --deep --sign - "$APP_DIR"

# artefakty electron-updater (zip + latest-mac.yml) obok DMG
mkdir -p release
cp desktop/release/*.zip desktop/release/latest-mac*.yml release/ 2>/dev/null || true

echo "== 5/5 DMG"
STAGE="$(mktemp -d)"; mkdir -p release
cp -R "dist/Perfo Daily Server.app" "$STAGE/"
cp -R "$APP_DIR" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/Czytaj mnie.txt" <<TXT
Perfo Daily $VERSION — instalacja na macOS

1. Przeciągnij "Perfo Daily Server" i "Perfo Daily" do folderu Applications.
   Aktualizacja: wybierz "Zastąp" przy obu, potem uruchom najpierw "Perfo Daily Server" (sam zamknie starszą wersję).
2. Komputer prowadzącego (lead): uruchom "Perfo Daily Server" — przy pierwszym starcie macOS zapyta o zgodę
   (aplikacja nie jest podpisana certyfikatem Apple): Ustawienia systemowe → Prywatność i ochrona → "Otwórz mimo to",
   albo prawy klik na aplikacji → Otwórz. Serwer otworzy przeglądarkę z kreatorem konta administratora
   i zarejestruje się do autostartu oraz codziennego przeliczenia o 07:00 (LaunchAgents).
3. Uruchom "Perfo Daily" (ikona w pasku menu). Na komputerze serwera łączy się automatycznie; na innych
   komputerach podaj adres serwera, np. http://10.0.5.12:8000.
4. Zapomniane hasło: ikona Perfo Daily w pasku menu → "Resetuj hasło administratora…" (tylko na komputerze serwera).

Dane i logi: ~/Library/Application Support/PerfoDaily (serwer) oraz /tmp/perfodaily.log.
Usunięcie autostartu: "/Applications/Perfo Daily Server.app/Contents/MacOS/PerfoDailyServer" --uninstall-launchagents
TXT
OUT="release/PerfoDaily-$VERSION-mac-$ARCH.dmg"; rm -f "$OUT"
hdiutil create -volname "Perfo Daily $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$OUT"
rm -rf "$STAGE"
echo "== Gotowe: $OUT"
