# Historia zmian — Perfo Daily

Każde wydanie publikuje tę listę na stronie pobierania i w opisie wydania. Nowa wersja = nowy wpis na górze
(format `## <wersja> — <data>`); publikacja bez wpisu dla swojej wersji się nie uda.

## 0.4.11 — 2026-12-17
- **Ruch Apple dla aplikacji „Predykcja zakupów”:** po porannym cyklu serwer liczy wyświetlenia kart produktu, koszyki i zakupy z GA4 oraz wyniki Shopping/PMax i wyszukiwane hasła z Google Ads dla linii Apple (iPhone, AirPods, Apple Watch; urządzenia i akcesoria osobno) i wypycha agregat dzień × konto × linia do repo predykcji. Konfiguracja i jednorazowe pobranie historii premier: Ustawienia Google → „Predykcja zakupów”. CLI: `python -m app.cli predykcja-ruch --od 2025-08-01`.

## 0.4.10 — 2026-12-17
- **Sieci firmowe z inspekcją SSL (np. Fortinet):** serwer ufa też certyfikatom z systemu (Pęk kluczy macOS, magazyn certyfikatów Windows), więc logowanie Google, pobieranie danych, aktualizacje i Claude działają w biurze, gdy IT wgra certyfikat firmowy do systemu. Wyłączenie: `PERFO_SYSTEM_CERTS=0`.

## 0.4.9 — 2026-12-16
- **Serwer aktualizuje się sam (Windows):** codziennie o 6:30, przed porannym przeliczeniem, oraz kilka minut po zalogowaniu (gdy komputer był wyłączony rano). Instalacja jest cicha, serwer uruchamia się ponownie sam. Wyłączenie: `AUTO_UPDATE=false` w pliku `.env` w katalogu danych. macOS: powiadomienie o nowej wersji (podmiana ręczna, bez podpisu Apple).
- **Historia zmian** na stronie pobierania i w opisie każdego wydania.
- Import dużych kont (x-kom): duplikaty produktów z wielu grup reklam są sumowane już przy pobieraniu, zapis do bazy idzie paczkami.
- Baza nie zgłasza już „database is locked” przy dużych importach (drugi zapis czeka do minuty).
- Nie można uruchomić dwóch pobierań naraz — drugie kliknięcie pokazuje „Pobieranie już trwa”.
- Produkty i landingi GA4 pobierane maksymalnie za 45 dni (reguły sięgają ok. 42 dni wstecz); pozostałe źródła za pełny wybrany okres.

## 0.4.7 — 2026-12-16
- Naprawiony „Błąd serwera” na końcu każdego pobierania z API (zapis dziennika zdarzeń).
- Błąd jednego źródła nie blokuje pozostałych; przy każdym źródle widać konkretny powód.
- Wyszukiwane hasła pobierane tylko z kliknięciami (reguły i tak wymagają kosztu lub konwersji).
- Wydania budują się po kolei — starsza wersja nie zostaje już oznaczona jako najnowsza.

## 0.4.6 — 2026-12-16
- Numer wersji w nagłówku aplikacji (z wersją aplikacji desktopowej, gdy się różni) i w podglądzie web.

## 0.4.5 — 2026-12-16
- „Sprawdź połączenia” przy błędzie Google Ads pokazuje listę kont Ads dostępnych dla połączonego konta Google (CID, nazwa, MCC).
- Krótkie komunikaty błędów Google Ads po polsku z podpowiedzią, co poprawić.

## 0.4.4 — 2026-12-16
- Google Ads bez developer tokenu — dostęp przez projekt Google Cloud (poziom Explorer/Basic), zgodnie ze zmianą Google z września 2026.

## 0.4.3 — 2026-12-16
- Instalator Windows uruchamia aplikację z właściwej ścieżki (błąd „Nie można odnaleźć określonego pliku”).
- Test instalacji aplikacji na Windowsie przy każdym wydaniu.

## 0.4.2 — 2026-12-16
- Podgląd web na Netlify (tylko do odczytu, hasło zespołu): lista dnia, status, historia. Ustawienia i „Publikuj teraz” w zakładce Dane.

## 0.4.1 — 2026-12-16
- Naprawione logowanie Google („invalid_grant: Missing code verifier”).

## 0.4.0 — 2026-12-16
- Automatyczna aktualizacja aplikacji desktopowej z publicznego repozytorium wydań.
- Reset hasła administratora (menu w zasobniku / skrót w menu Start).

## 0.1.0 – 0.3.1 — 2026-12-15
- Pierwsze wydania: instalator Windows z kreatorem konta administratora, wersja macOS (Apple Silicon i Intel), ikona z logo x-kom.
- Połączenie z Google (GA4, Google Ads) logowaniem kontem Google, import CSV, reguły i codzienna shortlista, widok statusu, warstwa Claude na kartach.
