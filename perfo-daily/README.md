# Perfo Daily — codzienna shortlista poprawek kampanii (x-kom / Neonet)

Aplikacja łączy eksporty **Google Ads** i **GA4**, przepuszcza je przez katalog reguł i codziennie pokazuje
specjaliście performance 5–10 kart „co, gdzie, dlaczego, jak naprawić, ile to warte”. Specjalista wykonuje
poprawkę w panelu Google Ads, odznacza kartę, a po 7 dniach aplikacja sprawdza, czy metryka się poprawiła.
Aplikacja **nie zmienia kampanii sama** — tylko rekomenduje.

Specyfikacja produktu (koncepcja, katalog reguł, scoring, roadmapa): dokument *Asystent kampanii performance
x-kom / Neonet — koncepcja i specyfikacja aplikacji* (Claude Docs). Ten katalog to faza **F0 — prototyp lokalny**.

```
perfo-daily/
├── backend/     FastAPI + SQLAlchemy (SQLite) — logowanie, import CSV, metryki, silnik reguł, API kart
│   ├── app/rules/catalog.yaml    katalog 29 reguł (REC-KOSZT / STRAT / CONT / KW / LAND / FEED / TRK)
│   ├── app/rules/accounts.yaml   konfiguracja kont: cele ROAS/CPA, marże per kategoria, brand, promocje
│   ├── app/pipeline/             import CSV (nagłówki PL/EN), metryki M-01..M-14, dane demo
│   └── tests/                    pytest (auth, CSRF, import, silnik, statusy, weryfikacja)
│   └── app/connectors/           konektor Google Ads API + GA4 Data API (alternatywa dla CSV)
├── frontend/    React + Vite — widoki Dziś / Status / Historia / Reguły / Dane (build serwowany przez backend)
├── desktop/     Electron — instalowany klient: ikona w zasobniku, powiadomienia, licznik kart
├── installer/   PyInstaller + Inno Setup + ikony z logo → jeden PerfoDaily-Setup.exe (build.ps1 / GitHub Actions)
└── run_daily.ps1  codzienne przeliczenie (Harmonogram zadań Windows, wersja z repo)
```

## Instalacja dla użytkownika (bez wiedzy technicznej)

1. Pobierz **`PerfoDaily-Setup-<wersja>.exe`** z zakładki *Releases* repozytorium (lub od leada).
2. Uruchom. SmartScreen pokaże ostrzeżenie (instalator bez certyfikatu): *Więcej informacji → Uruchom mimo to*.
3. Wybierz typ instalacji:
   - **Serwer + aplikacja** — na komputerze osoby prowadzącej (lead / Michał). Serwer trzyma dane i liczy listy.
   - **Tylko aplikacja** — na komputerach specjalistów; przy pierwszym starcie wpisują adres serwera, który dostaną od leada
     (np. `http://10.0.5.12:8000`).
4. Dalej → Zainstaluj. Po instalacji otworzy się przeglądarka z **kreatorem konta administratora** (imię, e-mail, hasło,
   opcjonalnie dane demo). Od tej chwili serwer startuje sam przy logowaniu do Windows i codziennie o 07:00 pobiera dane
   i przelicza listę (Harmonogram zadań: `PerfoDaily-Server`, `PerfoDaily-Daily`).
5. Aplikacja desktopowa (ikona w zasobniku) loguje się do serwera tym samym kontem.

Zapomniane hasło: menu Start → **Resetuj hasło administratora Perfo Daily** → otwiera się strona (tylko z komputera
serwera, link ważny 30 min), na której wybierasz konto i ustawiasz nowe hasło.

Dane, baza i logi: `%LOCALAPPDATA%\PerfoDaily` (skrót „Dane i logi Perfo Daily” w menu Start). Odinstalowanie przez
*Aplikacje → Perfo Daily* usuwa program i zadania z harmonogramu; dane zostają.

Serwer domyślnie nasłuchuje tylko na tym komputerze (`127.0.0.1`). Żeby specjaliści łączyli się z sieci firmowej, w pliku
`%LOCALAPPDATA%\PerfoDaily\.env` ustaw `HOST=0.0.0.0` i `TRUSTED_ORIGINS=http://<adres-ip-komputera>:8000`, a w zaporze
Windows otwórz port 8000 dla sieci prywatnej. Docelowo (F1) serwer stoi na VM x-kom za HTTPS.

### macOS

Z *Releases* pobierz `PerfoDaily-<wersja>-mac-arm64.dmg` (Apple Silicon) lub `-mac-x64.dmg` (Intel). W obrazie są dwie
aplikacje: **Perfo Daily Server** (serwer; przy pierwszym starcie kreator konta, autostart i codzienne przeliczenie 07:00
przez LaunchAgents) i **Perfo Daily** (klient w pasku menu). Aplikacje są podpisane tylko ad hoc — przy pierwszym
uruchomieniu macOS pokaże ostrzeżenie: *prawy klik → Otwórz* lub *Ustawienia → Prywatność i ochrona → Otwórz mimo to*.
Reset hasła: ikona Perfo Daily w pasku menu → *Resetuj hasło administratora…*. Dane: `~/Library/Application Support/PerfoDaily`.
Build lokalny: `bash installer/build-mac.sh` (Xcode CLT, Python, Node).

### Budowanie instalatora

- **GitHub Actions** (bez niczego lokalnie): *Actions → „Perfo Daily — instalator Windows” → Run workflow* — plik
  `PerfoDaily-Setup-<wersja>.exe` w artefaktach; `git tag perfo-v0.1.1 && git push --tags` publikuje go w *Releases*.
- **Lokalnie na Windows**: `winget install JRSoftware.InnoSetup`, potem `.\build.ps1` w `perfo-daily\` → `release\`.

Składniki: `installer/perfo-server.spec` (PyInstaller, serwer + frontend w jednym katalogu, bez konsoli),
`installer/PerfoDaily.iss` (Inno Setup: komponenty serwer/aplikacja, zadania harmonogramu, konfiguracja aplikacji
z adresem serwera), `installer/branding/make_icons.py` (ikony z logo).

### Logo firmy w ikonie i instalatorze

Wrzuć plik **`installer/branding/logo.png`** (logo x-kom z materiałów brandowych: PNG z przezroczystością, kwadrat lub
zbliżony, min. 512 px) i uruchom `python installer/branding/make_icons.py --bg "#<kolor-tła>"` (lub po prostu zbuduj
instalator — skrypt robi to sam). Powstaną: ikona aplikacji i serwera (`.ico`, `.png`), ikona w zasobniku oraz grafiki
ekranów instalatora. `--no-tile` użyje logo bez kafelka w tle. Bez pliku logo używany jest neutralny znak Perfo Daily.

## Konektor API (Google Ads + GA4) — zamiast ręcznych eksportów

### Najprościej: logowanie kontem Google z aplikacji (GA4 od razu, Google Ads po dodaniu developer tokenu)

1. **Klient OAuth** (raz, 5 minut, dowolne konto Google): [console.cloud.google.com](https://console.cloud.google.com) →
   nowy projekt (np. „Perfo Daily”) → *APIs & Services → Library*: włącz **Google Analytics Data API** i **Google Ads API**
   → *OAuth consent screen*: typ *External*, nazwa „Perfo Daily”, dodaj swój e-mail jako test user (w trybie testowym
   logować się mogą tylko dodani użytkownicy — wystarczy jedno konto z dostępem do GA4 obu firm) → *Credentials → Create
   credentials → OAuth client ID → Desktop app* → skopiuj **Client ID** i **Client secret**.
2. W aplikacji (admin): *Dane → Połączenie z Google → Ustawienia Google* → wklej Client ID i Client secret → Zapisz.
3. *Połącz konto Google* → otworzy się strona Google → zaloguj się kontem, które ma dostęp do GA4 x-kom (152611848) i
   Neonet (252622930) → zgoda → „Połączono z Google”. Token zapisuje się w `%LOCALAPPDATA%\PerfoDaily\google_token.json`.
4. *Konektor API → Sprawdź połączenia* → GA4 OK → *Pobierz z API (60 dni)* → *Przelicz*. Od tej chwili zadanie
   `PerfoDaily-Daily` codziennie dociąga ostatnie 3 dni.
5. **Google Ads API** wymaga dodatkowo **developer tokenu** z konta MCC (Google Ads → Narzędzia → Centrum API; poziom
   *Basic access*, Google rozpatruje wniosek kilka dni). Wpisz go i ID konta MCC w *Ustawieniach Google* — zalogowane
   konto Google musi mieć dostęp do kont 460-390-0876 (x-kom) i 124-573-8129 (Neonet) przez to MCC. Do tego czasu dane
   Google Ads wgrywasz z CSV, a GA4 idzie z API.

### Alternatywnie: konto serwisowe / zmienne w .env (jak w aplikacji rentowności)

Perfo Daily ma własny konektor (`backend/app/connectors/`) na tych samych danych dostępowych, co aplikacja rentowności —
jeśli masz już jej `.env`, skopiuj z niego zmienne `GOOGLE_ADS_*` i `GOOGLE_APPLICATION_CREDENTIALS`.

1. **Dostępy** (raz, najdłuższy etap — szczegóły w `../README.md`): developer token Google Ads (min. *Basic access*,
   konto MCC), klient OAuth typu *Desktop app* w projekcie GCP z włączonymi *Google Ads API* i *Google Analytics Data
   API*, konto serwisowe GCP (plik JSON) dodane w GA4 jako *Viewer* do usługi x-kom i Neonet.
2. **Refresh token**: `pip install google-auth-oauthlib` i `python ..\scripts\google_ads_auth.py --client-id … --client-secret …`
   (skrypt z aplikacji rentowności), logowanie kontem z dostępem do MCC.
3. **`.env`** (w repo: `perfo-daily/.env`; w wersji zainstalowanej: `%LOCALAPPDATA%\PerfoDaily\.env`):
   ```ini
   GOOGLE_ADS_DEVELOPER_TOKEN=...
   GOOGLE_ADS_CLIENT_ID=...
   GOOGLE_ADS_CLIENT_SECRET=...
   GOOGLE_ADS_REFRESH_TOKEN=...
   GOOGLE_ADS_LOGIN_CUSTOMER_ID=1234567890          # MCC, bez myślników
   GOOGLE_APPLICATION_CREDENTIALS=C:\sekrety\ga4-service-account.json
   SYNC_LOOKBACK_DAYS=3                             # ile dni wstecz nadpisywać codziennie
   ```
4. **Konta**: w aplikacji *Dane → Konfiguracja konta* wpisz **Google Ads Customer ID** (`123-456-7890`) i **GA4 property ID**
   dla x-kom i Neonet (albo w `backend/app/rules/accounts.yaml`).
5. **Biblioteki** (tylko wersja z repo; instalator ma je w pakiecie): `pip install -r backend/requirements-connectors.txt`.
6. **Test i pierwsze pobranie**: *Dane → Konektor API → Sprawdź połączenia*, potem *Pobierz z API* (np. 60 dni) — albo z CLI:
   `python -m app.cli check` i `python -m app.cli sync --days 60`. Potem *Przelicz*.
7. Codziennie: `run_daily.ps1` / zadanie `PerfoDaily-Daily` wykonuje `sync` (ostatnie `SYNC_LOOKBACK_DAYS` dni, nadpisanie
   dojrzewających danych GA4) → `run` → `verify`.

Co pobiera konektor: kampanie (koszt, kliknięcia, konwersje, udział w wyświetleniach, utracony IS budżet/ranking, strategia,
tROAS/tCPA, budżet), grupy reklam (+ siła reklamy, liczba nagłówków/opisów RSA, status zasad, final URL), wyszukiwane hasła
(+ czy dodane jako słowo), słowa kluczowe (+ wynik jakości), produkty Shopping/PMax; z GA4: sesje, zaangażowanie, koszyk,
checkout, zakupy, przychód per kampania, landing i urządzenie (+ wyświetlenia produktów z `view_item`). Dopasowanie po
`sessionGoogleAdsCampaignId` (wymaga połączenia GA4 ↔ Ads), awaryjnie `sessionCampaignId`. Dostępność produktu i status
w Merchant Center nie są w Google Ads API — reguła FEED-02 odpala z nich tylko przy imporcie CSV z kolumną dostępności;
podpięcie Merchant Center API jest w planie F1.

## Uruchomienie lokalne z repo (deweloperskie, Windows, PowerShell)

Wymagania: Python 3.11+, Node 20+.

```powershell
cd perfo-daily
copy .env.example .env
# wygeneruj SECRET_KEY i wklej do .env:
python -c "import secrets; print(secrets.token_urlsafe(48))"

# backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m app.cli create-admin --email twoj@email.pl --name "Michał"   # lub pomiń: kreator w przeglądarce przy pierwszym wejściu
python -m app.cli seed-demo          # 60 dni danych syntetycznych dla xkom i neonet (opcjonalnie)
python -m app.cli run                # przeliczenie listy za wczoraj
pytest                               # 13 testów

# frontend (build trafia do frontend/dist i jest serwowany przez backend pod http://127.0.0.1:8000)
cd ..\frontend
npm install
npm run build

# start serwera
cd ..\backend
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Otwórz `http://127.0.0.1:8000`, zaloguj się kontem admina. Dokumentacja API (tylko w `ENV=dev`): `/api/docs`.

Tryb deweloperski frontendu z hot-reloadem: `npm run dev` w `frontend/` (port 5173, proxy `/api` → 8000).

## Dane: eksporty CSV z paneli

Zakładka **Dane → Import CSV**. Źródła i minimalne kolumny (nazwy PL i EN rozpoznawane automatycznie,
wiersze „Łącznie” pomijane, liczby w formacie `2 345,67` i `1,234.56` parsowane):

| Źródło | Skąd | Wymagane kolumny | Do czego |
|---|---|---|---|
| `ads_campaign` | Google Ads → Kampanie → segment *Dzień* | Dzień, Kampania, Identyfikator kampanii, Koszt (+ wyświetlenia, kliknięcia, konwersje, wart. konw., udział w wyśw., utracony IS budżet/ranking, typ, stan, strategia, budżet) | reguły KOSZT, STRAT, TRK |
| `ads_adgroup` | Grupy reklam → segment *Dzień* | Dzień, Identyfikator kampanii, Identyfikator grupy reklam, Grupa reklam, Koszt (+ siła reklamy, końcowy URL, stan zasad) | CONT, LAND |
| `ads_search_terms` | Wyszukiwane hasła → segment *Dzień* | Dzień, Identyfikator kampanii, Identyfikator grupy reklam, Wyszukiwane hasło, Koszt (+ Dodano/Wykluczono) | KW-01, KW-02, KW-04 |
| `ads_keywords` | Słowa kluczowe → segment *Dzień* | Dzień, Id kampanii, Id grupy reklam, Słowo kluczowe, Koszt (+ wynik jakości) | KW-03 |
| `ads_products` | Produkty (PMax/Shopping) → segment *Dzień* | Dzień, Identyfikator kampanii, Identyfikator produktu, Koszt (+ tytuł, kategoria, dostępność, stan produktu) | FEED |
| `ga4_campaign` | GA4 → Pozyskiwanie ruchu, wymiar *Identyfikator kampanii sesji* + Data | Data, Identyfikator kampanii sesji, Sesje (+ sesje z zaangażowaniem, dodania do koszyka, zakupy, przychody) | wszystkie reguły z GA4 |
| `ga4_landing` | GA4 → Strona docelowa × Identyfikator kampanii sesji + Data | Data, Id kampanii, Strona docelowa, Sesje (+ zaangażowane, wyświetlenia produktów, koszyk, zakupy) | LAND-01..03 |
| `ga4_device` | GA4 → Kategoria urządzenia × Id kampanii sesji + Data | Data, Id kampanii, Kategoria urządzenia, Sesje (+ zakupy, przychody) | LAND-04 |

Plik z datami D1–Dn **zastępuje** te daty w bazie dla danego źródła i konta — bezpieczny re-import i nadpisanie
D-1 po domknięciu danych GA4 (48 h). Z CLI: `python -m app.cli import --account xkom --source ads_campaign --file raport.csv`.

Reguły, które wymagają danych spoza eksportów CSV (zasoby PMax, rozszerzenia), są w katalogu z `enabled: false`
i opisem, czego brakuje — włączymy je w F1 razem z konektorami API z aplikacji rentowności (`../app/connectors`).

## Jak powstaje lista dnia

1. `python -m app.cli run` (lub przycisk **Przelicz** dla roli lead/admin) buduje ramki metryk per poziom:
   konto, kampania, grupa reklam, landing, urządzenie, wyszukiwane hasło, słowo kluczowe, produkt
   (`backend/app/pipeline/metrics.py`; okna 1/3/7/28 dni + baseline 14 dni z wykluczeniem dni promocji).
2. Każda reguła z `catalog.yaml` to warunek `pandas.query` + wzór na wartość w zł/dzień + szablon karty.
   Progi (`params`) lead zmienia w zakładce **Reguły** bez deployu; nadpisania trafiają do `rule_overrides`.
3. Score = `value × confidence × urgency × novelty`; karty krytyczne zawsze na liście, poza tym max 10 kart i
   max 4 z jednej kategorii; jeden obiekt = jedna karta (reszta sygnałów w „powiązane”); karta TRK/LAND dla
   kampanii wycisza jej karty KOSZT/STRAT (najpierw przyczyna).
4. Statusy: **Zrobione** → wyciszenie reguły dla obiektu na `cooldown_days` i weryfikacja metryki po
   `verify_after_days`; **Odłożone** → wraca w terminie z novelty 0,5; **Odrzucone** z powodem → wyciszenie
   30 dni (lub na stałe); reguła z > 40% odrzuceń jest flagowana w widoku Reguły.
5. `python -m app.cli verify` (uruchamiane też po `run`) porównuje metrykę przed/po dla kart „Zrobione” i zapisuje
   odzyskaną wartość widoczną w **Historii**.

Dry run bez zapisu: `python -m app.cli run --dry-run` (lub przycisk w zakładce Dane).

## Widok Status (dla leada)

`/api/status` i zakładka **Status**: dla każdego konta świeżość danych Ads i GA4 (zielony ≤ 2 dni, żółty ≤ 4, czerwony
dalej), wynik ostatniego przeliczenia, postęp obsługi listy dnia (zrobione / odłożone / odrzucone / otwarte, w tym
krytyczne), wartość otwartych i zrobionych kart, aktywność zespołu w wybranym okresie (kto ile obsłużył i jaką
wartość), wyniki weryfikacji z 30 dni (poprawa / bez zmian / brak danych, odzyskane zł/dzień), ostatnie importy per
źródło i reguły flagowane do przeglądu (> 40% odrzuceń). Odświeża się co 2 minuty.

## Nowe źródła i raporty (0.6–0.7)

- **Performance Max**: grupy plików pobierane z Ads API (`asset_group`), reguły REC-PMAX-01..04.
- **Historia zmian**: `change_event` (30 dni) — reguła REC-STRAT-CHG-01 i informacja „czy zmianę zrobiono” w weryfikacji; weryfikacja korygowana o grupę kontrolną (≥5 nieruszanych obiektów).
- **Ceny konkurencji**: API monitoringu cen (`/api/meta.json`, `/api/ceny.csv`, HTTP Basic) → tabela `competitor_prices`, reguła REC-CENA-01. Ustawienia: Dane → Ceny konkurencji.
- **Merchant Center**: Merchant API `reports:search` (`product_view`), zakres OAuth `content`; w Google Cloud włącz *Merchant API*. ID MC w Kalibracji konta. Reguła REC-FEED-04, dane zasilają REC-FEED-02.
- **Skrót dnia i raport mailowy**: `app/brief.py`, generowany po cyklu o 7:00; SMTP i odbiorcy w Dane → Raport mailowy.
- **Sekrety**: `app/secret_store.py` — Windows: Menedżer poświadczeń (`PERFO_KEYRING=0` wyłącza), macOS/Linux: `.env` z uprawnieniami 600 (`PERFO_KEYRING=1` wymusza Pęk kluczy). Test w CI: `PerfoDailyServer.exe --check-secrets`.

## Aktualizacje

**Serwer (Windows) aktualizuje się sam** od 0.4.9: zadania Harmonogramu `PerfoDaily-Update` (codziennie 6:30, przed cyklem o 7:00) i `PerfoDaily-UpdateLogon` (5 min po zalogowaniu) uruchamiają `PerfoDailyServer.exe --self-update` — jeśli w repo publicznym jest nowsza wersja, instalator instaluje ją cicho i uruchamia serwer ponownie. Wyłączenie: `AUTO_UPDATE=false` w `.env` w katalogu danych. Log: `server.log` (`perfo.update`).

**Historia zmian:** każda nowa wersja wymaga wpisu w `CHANGELOG.md` (`## <wersja> — <data>`) — bez niego publikacja zatrzymuje się na pierwszym kroku. Workflow wstawia zmiany do opisu wydania, do README repo publicznego (ostatnie 6 wersji) i kopiuje tam `CHANGELOG.md`.

Pliki wydań trafiają do publicznego repo **levelupstudioPL/performance-app-public** (tylko instalatory, bez kodu) — link
do pobrania dla zespołu: https://github.com/levelupstudioPL/performance-app-public/releases/latest.

- **Interfejs i reguły** żyją na serwerze: aplikacja desktopowa ładuje je z serwera, więc specjaliści widzą zmiany od razu
  po aktualizacji serwera.
- **Serwer** sprawdza wydania co 6 h; admin widzi baner „Dostępna nowa wersja” → na Windows *Aktualizuj serwer teraz*
  pobiera instalator i uruchamia go cicho (`/VERYSILENT`), serwer startuje ponownie sam; na macOS pobiera DMG i otwiera
  (podmiana ręczna — Gatekeeper nie pozwala cicho podmieniać aplikacji bez podpisu Apple).
- **Aplikacja desktopowa**: `electron-updater` sprawdza wydania co 4 h; na Windows pobiera w tle i instaluje przy zamknięciu
  (lub z menu w zasobniku „Zainstaluj aktualizację”); na macOS bez certyfikatu Developer ID tylko powiadamia z linkiem.
- Publikacja: workflow z `publish=true` (lub tag `perfo-v*`) tworzy wydanie w repo publicznym przez sekret `RELEASES_TOKEN`
  (fine-grained PAT z *Contents: Read and write* tylko do `performance-app-public`).

## Warstwa Claude na kartach

Admin wpisuje klucz API Anthropic w *Dane → Połączenie z Google → Ustawienia Claude* (klucz z console.anthropic.com,
zapis do `.env` w katalogu danych). Potem na każdej karcie: **Dlaczego to problem?** (wyjaśnienie + hipotezy + jak je
sprawdzić), **Zaproponuj nagłówki RSA** (karty CONT: 15 nagłówków ≤ 30 zn. i 4 opisy ≤ 90 zn. na bazie najlepszych
wyszukiwanych haseł grupy; klik kopiuje), **Pogrupuj wykluczenia** (karty KW-01/KW-04: listy wykluczeń z typem
dopasowania + hasła, których nie wykluczać) i pole **Zapytaj** o dowolne pytanie w kontekście karty.
Claude nie decyduje, co jest problemem (robią to reguły) i nie zmienia kampanii; dostaje wyłącznie zagregowane metryki
karty i nazwy obiektów, z filtrem adresów e-mail i numerów telefonów. Każde wywołanie trafia do logu audytu.

## Bezpieczeństwo (F0)

- Konta lokalne: bcrypt (12 rund), polityka hasła (12+ znaków), wymuszona zmiana hasła tymczasowego.
- Sesje po stronie serwera: w cookie tylko losowy token (`httpOnly`, `SameSite=Lax`, `Secure` w prod), w bazie
  jego SHA-256; TTL 12 h + wygaszanie po 2 h bezczynności; zmiana hasła unieważnia wszystkie sesje.
- CSRF: nagłówek `X-CSRF-Token` dla każdego żądania modyfikującego + weryfikacja `Origin` względem
  `TRUSTED_ORIGINS` (własny origin serwera zawsze zaufany, więc klient desktopowy działa bez konfiguracji).
- Blokada konta po 5 nieudanych logowaniach (15 min), rate limit 10 prób/min per IP (trwały, w bazie),
  stały czas odpowiedzi przy nieistniejącym e-mailu.
- Role: `specialist` (karty i statusy swoich kont), `lead` (+ progi reguł, konfiguracja konta, przeliczenie),
  `admin` (+ użytkownicy, dane demo). Ograniczenie użytkownika do listy kont.
- Nagłówki: `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Cache-Control: no-store`; w prod dodatkowo
  HSTS i CSP. Pełny log audytu (`audit_log`): logowania, zmiany statusów, progów, importy.
- Sekrety tylko w `.env` (poza repo). `ENV=prod` odmawia startu bez `SECRET_KEY`.
- Do zrobienia w F1: SSO Microsoft Entra ID jako drugi provider, przegląd Bezpieki, HTTPS za reverse proxy.

## Aplikacja desktopowa (`desktop/`)

Cienki klient Electron: ładuje interfejs bezpośrednio z serwera (ten sam kod co web, więc aktualizacje
frontendu nie wymagają nowego instalatora), a dodaje ikonę w zasobniku, powiadomienie systemowe o nowej liście
dnia, licznik otwartych kart na ikonie, autostart i pamiętanie adresu serwera. Odznaczenie karty w aplikacji
trafia do API (`POST /api/cards/{id}/status`) i uruchamia 7-dniową weryfikację jak w wersji web.

```powershell
cd desktop
npm install
npm start                    # uruchomienie deweloperskie — przy pierwszym starcie podaj adres serwera
npm run dist                 # instalator Windows: desktop\release\PerfoDaily-Setup-0.1.0.exe (NSIS)
```

Zabezpieczenia: `contextIsolation`, `sandbox`, brak `nodeIntegration`; most `window.perfoDesktop` z pięcioma
funkcjami; nawigacja tylko w obrębie serwera, linki do Google Ads otwierają domyślną przeglądarkę; dozwolone
adresy `https://` lub `http://` w sieci lokalnej / VPN. Instalator nie jest podpisany — SmartScreen pokaże
ostrzeżenie do czasu zakupu certyfikatu code-signing (do ustalenia z IT x-kom).

## Codzienne przeliczenie

`run_daily.ps1` — rejestracja w Harmonogramie zadań Windows (instrukcja w pliku); docelowo cron na VM x-kom o 07:00.

## Co dalej (zgodnie z roadmapą)

- **F1**: dane produkcyjne z API (konektory z `../app/connectors`), SSO Entra ID, ClickHouse zamiast SQLite,
  deep linki z Customer ID, reguły CONT-03/CONT-05 na asset report.
- **F2**: kalibracja progów na 90 dniach historii z leadem SEM (dry run + statystyka odrzuceń).
- **F3**: pilotaż z zespołem Perfo x-kom, powiadomienia Teams, propozycje RSA z LLM (`action.llm_suggest`).

## Podgląd web (Netlify)

Lista dnia, status i historia w przeglądarce — bez instalowania czegokolwiek, **tylko do odczytu** (odhaczanie zostaje w aplikacji). Działa jak monitoring cen: serwer liczy lokalnie, po porannym cyklu wypycha `perfo-daily/web/data/export.json` do repo przez API GitHuba, Netlify publikuje nową wersję. Dane nie leżą w katalogu publicznym — serwuje je funkcja Netlify tylko po zalogowaniu hasłem zespołu (podpisane ciasteczko, 12 h).

**Jednorazowo w Netlify** (Add new site → Import from Git → to repo):
1. *Base directory*: `perfo-daily/web` (reszta z `netlify.toml`).
2. *Site configuration → Environment variables*:
   - `WEB_PASSWORD` — hasło zespołu, min. 12 znaków,
   - `WEB_SECRET` — losowy ciąg min. 32 znaki (np. `openssl rand -base64 48`); zmiana wylogowuje wszystkich.
3. Deploy.

**W aplikacji** (Dane → Podgląd web, admin): repo `levelupstudioPL/xkom-campaign-profitability`, token GitHub (fine-grained, *Contents: Read and write* tylko do tego repo), gałąź `main`, adres strony z Netlify → *Zapisz* → *Publikuj teraz*. Od tej pory publikacja idzie automatycznie po cyklu o 7:00. Ręcznie: `python -m app.cli publish-web` (albo `--out plik.json` bez pushu).

Commity z danymi omijają CI (`paths-ignore` w `ci.yml`).
