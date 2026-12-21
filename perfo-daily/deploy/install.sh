#!/usr/bin/env bash
# Perfo Daily — instalacja serwera na VPS (Ubuntu 24.04 / Debian 12), jako root:
#   curl -fsSL https://raw.githubusercontent.com/levelupstudioPL/performance-app-public/main/install.sh -o install.sh
#   sudo bash install.sh perfo.twojadomena.pl
# Co robi: Python + Caddy (HTTPS z Let's Encrypt), użytkownik systemowy „perfo", usługa systemd,
# poranny cykl 07:00, aktualizacja 06:30, zapora (22/80/443), konto administratora.
set -euo pipefail
DOMAIN="${1:-}"
[ "$(id -u)" = 0 ] || { echo "Uruchom jako root (sudo)."; exit 1; }
[ -n "$DOMAIN" ] || { echo "Użycie: sudo bash install.sh perfo.twojadomena.pl"; exit 1; }
RAW="https://raw.githubusercontent.com/levelupstudioPL/performance-app-public/main/deploy"

echo "== Pakiety"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip curl ca-certificates gnupg sqlite3 ufw debian-keyring debian-archive-keyring apt-transport-https
if ! command -v caddy >/dev/null; then
  curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q && apt-get install -y -q caddy
fi
timedatectl set-timezone Europe/Warsaw || true

echo "== Użytkownik i katalogi"
id perfo >/dev/null 2>&1 || useradd --system --home /var/lib/perfo-daily --shell /usr/sbin/nologin perfo
install -d -o perfo -g perfo -m 700 /var/lib/perfo-daily
install -d -m 755 /etc/perfo-daily /opt/perfo-daily
if [ ! -f /etc/perfo-daily/perfo.env ]; then
  cat > /etc/perfo-daily/perfo.env <<ENV
ENV=prod
PERFO_DATA_DIR=/var/lib/perfo-daily
SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')
COOKIE_SECURE=true
TRUSTED_ORIGINS=["https://$DOMAIN"]
CORS_ORIGINS=["https://$DOMAIN"]
OPEN_BROWSER=false
AUTO_UPDATE=false
TZ=Europe/Warsaw
ENV
  chown root:perfo /etc/perfo-daily/perfo.env; chmod 640 /etc/perfo-daily/perfo.env
fi

echo "== Aplikacja"
for f in perfo-update.sh perfo-daily.service perfo-daily-cycle.service perfo-daily-cycle.timer perfo-daily-update.service perfo-daily-update.timer perfo-cli; do
  curl -fsSL "$RAW/$f" -o "/opt/perfo-daily/$f"
done
install -m 755 /opt/perfo-daily/perfo-update.sh /usr/local/bin/perfo-update
install -m 755 /opt/perfo-daily/perfo-cli /usr/local/bin/perfo-cli
cp /opt/perfo-daily/perfo-daily*.service /opt/perfo-daily/perfo-daily*.timer /etc/systemd/system/
/usr/local/bin/perfo-update --force

echo "== HTTPS (Caddy)"
cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
	encode gzip
	request_body {
		max_size 300MB
	}
	reverse_proxy 127.0.0.1:8000
}
CADDY
systemctl reload caddy || systemctl restart caddy

echo "== Usługi"
systemctl daemon-reload
systemctl enable --now perfo-daily.service perfo-daily-cycle.timer perfo-daily-update.timer

echo "== Zapora"
ufw allow OpenSSH >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null

echo "== Konto administratora"
sleep 3
if [ "$(sqlite3 /var/lib/perfo-daily/perfo.db 'select count(*) from users' 2>/dev/null || echo 0)" = 0 ]; then
  read -rp "E-mail administratora: " ADMIN_EMAIL </dev/tty
  read -rp "Imię i nazwisko: " ADMIN_NAME </dev/tty
  perfo-cli create-admin --email "$ADMIN_EMAIL" --name "$ADMIN_NAME"
fi

echo
echo "Gotowe: https://$DOMAIN"
echo "Teraz w Google Cloud dodaj adres przekierowania OAuth: https://$DOMAIN/api/google/callback"
