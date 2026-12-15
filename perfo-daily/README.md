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
├── frontend/    React + Vite — widoki Dziś / Status / Historia / Reguły / Dane (build serwowany przez backend)
├── desktop/     Electron — instalowany klient: ikona w zasobniku, powiadomienia, licznik kart
└── run_daily.ps1  codzienne przeliczenie (Harmonogram zadań Windows)
```

## Uruchomienie lokalne (Windows, PowerShell)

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
python -m app.cli create-admin --email twoj@email.pl --name "Michał"   # hasło z promptu (min. 12 znaków, duża/mała litera, cyfra)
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
