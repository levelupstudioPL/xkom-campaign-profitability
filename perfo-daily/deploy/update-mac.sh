#!/usr/bin/env bash
# Perfo Daily — instalacja lub aktualizacja na Macu jednym poleceniem (Terminal):
#   curl -fsSL https://raw.githubusercontent.com/levelupstudioPL/performance-app-public/main/deploy/update-mac.sh | bash
# Zamyka działającą starą wersję, podmienia obie aplikacje w Applications i uruchamia nową. Dane i ustawienia zostają.
set -euo pipefail

main() {
  [ "$(uname -s)" = "Darwin" ] || { echo "To polecenie jest tylko dla Maca."; exit 1; }
  local repo="levelupstudioPL/performance-app-public" arch tag ver url tmp mnt app dir label
  arch="$(uname -m)"; [ "$arch" = "arm64" ] || arch="x64"
  # w Terminalu uruchomionym przez Rosettę uname pokazuje x86_64 mimo procesora M
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = "1" ] && arch="arm64"

  echo "== Sprawdzam najnowszą wersję"
  # adres przekierowania zamiast API: bez limitu zapytań
  tag="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest")"; tag="${tag##*/}"
  ver="${tag#perfo-v}"
  url="https://github.com/$repo/releases/download/$tag/PerfoDaily-$ver-mac-$arch.dmg"
  tmp="$(mktemp -d)"; mnt="$tmp/dmg"; mkdir "$mnt"
  trap 'hdiutil detach -quiet "'"$mnt"'" >/dev/null 2>&1 || true; rm -rf "'"$tmp"'"' EXIT

  echo "== Pobieram Perfo Daily $ver ($arch)"
  curl -fL --progress-bar -o "$tmp/p.dmg" "$url"
  hdiutil attach -quiet -nobrowse -readonly -mountpoint "$mnt" "$tmp/p.dmg" </dev/null
  for app in "Perfo Daily Server.app" "Perfo Daily.app"; do
    [ -d "$mnt/$app" ] || { echo "BŁĄD: w obrazie brakuje $app"; exit 1; }
  done
  [ -w /Applications ] || { echo "BŁĄD: to konto nie może zapisywać w folderze Applications (potrzebny administrator Maca)."; exit 1; }

  echo "== Zamykam starą wersję"
  for label in server daily; do      # autostart zapisze od nowa nowa wersja, ze swoją ścieżką
    launchctl remove "pl.levelupstudio.perfodaily.$label" 2>/dev/null || true
    rm -f "$HOME/Library/LaunchAgents/pl.levelupstudio.perfodaily.$label.plist"
  done
  stop TERM; for _ in 1 2 3 4 5 6 7 8 9 10; do running || break; sleep 1; done
  if running; then stop KILL; sleep 1; fi

  echo "== Podmieniam aplikacje"
  for app in "Perfo Daily Server.app" "Perfo Daily.app"; do
    for dir in "$HOME/Applications" "$HOME/Desktop" "$HOME/Downloads"; do   # zapomniane kopie uruchamiałyby starą wersję
      if [ -d "$dir/$app" ]; then
        mkdir -p "$HOME/.Trash" && mv "$dir/$app" "$HOME/.Trash/${app%.app} $(date +%s).app" && echo "   stara kopia z $dir → Kosz"
      fi
    done
    rm -rf "/Applications/$app"
    ditto "$mnt/$app" "/Applications/$app"
  done

  echo "== Uruchamiam $ver"
  open "/Applications/Perfo Daily Server.app"
  local got="" i
  for i in $(seq 1 60); do
    got="$(curl -fsS --noproxy '*' -m 3 http://127.0.0.1:8000/api/setup/status 2>/dev/null | sed -n 's/.*"version":"\([^"]*\)".*/\1/p' || true)"
    [ -n "$got" ] && break
    sleep 2
  done
  if [ "$got" != "$ver" ]; then
    echo "BŁĄD: serwer zgłasza wersję „${got:-brak odpowiedzi}” zamiast $ver. Ostatnie linie logu:"
    tail -n 15 "$HOME/Library/Application Support/PerfoDaily/server.log" 2>/dev/null || true
    exit 1
  fi
  open "/Applications/Perfo Daily.app"
  echo; echo "Gotowe — działa Perfo Daily $got."
}

running() { pgrep -f "(Perfo Daily Server|Perfo Daily)\.app/Contents/" >/dev/null; }
stop() { pkill "-$1" -f "(Perfo Daily Server|Perfo Daily)\.app/Contents/" || true; }

main "$@"
