#!/usr/bin/env bash
# Perfo Daily — instalacja/aktualizacja wersji serwerowej (Linux) z publicznych wydań.
# Uruchamiane przez install.sh i codziennie przez perfo-daily-update.timer (06:30).
set -euo pipefail
REPO="levelupstudioPL/performance-app-public"
ASSET="perfo-daily-server-linux.tar.gz"
BASE=/opt/perfo-daily
mkdir -p "$BASE/releases"

json=$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest")
tag=$(printf '%s' "$json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')
ver=${tag#perfo-v}
url=$(printf '%s' "$json" | python3 -c "import json,sys; print(next(a['browser_download_url'] for a in json.load(sys.stdin)['assets'] if a['name']=='$ASSET'))")
cur=$(cat "$BASE/current/VERSION" 2>/dev/null || echo none)
if [ "$cur" = "$ver" ] && [ "${1:-}" != "--force" ]; then echo "Aktualna wersja: $ver"; exit 0; fi

echo "Instaluję $ver (było: $cur)…"
dst="$BASE/releases/$ver"; tmp=$(mktemp -d)
curl -fsSL "$url" -o "$tmp/p.tgz"
rm -rf "$dst"; mkdir -p "$dst"; tar -xzf "$tmp/p.tgz" -C "$dst" --strip-components=1; rm -rf "$tmp"
python3 -m venv "$dst/venv"
"$dst/venv/bin/pip" install -q --upgrade pip
"$dst/venv/bin/pip" install -q -r "$dst/backend/requirements.txt"
echo "$ver" > "$dst/VERSION"
chown -R root:root "$dst"

if [ -f /var/lib/perfo-daily/perfo.db ]; then   # kopia bazy przed podmianą wersji
  mkdir -p /var/lib/perfo-daily/backups
  sqlite3 /var/lib/perfo-daily/perfo.db ".backup '/var/lib/perfo-daily/backups/przed-$ver.db'" || true
  chown -R perfo:perfo /var/lib/perfo-daily/backups
fi
ln -sfn "$dst" "$BASE/current.new" && mv -Tf "$BASE/current.new" "$BASE/current"
systemctl restart perfo-daily.service 2>/dev/null || true
# zostaw 3 ostatnie wersje
ls -1dt "$BASE"/releases/*/ | tail -n +4 | xargs -r rm -rf
echo "Perfo Daily $ver zainstalowany."
