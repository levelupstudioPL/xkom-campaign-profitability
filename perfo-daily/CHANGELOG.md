# Historia zmian — Perfo Daily

Każde wydanie publikuje tę listę na stronie pobierania i w opisie wydania. Nowa wersja = nowy wpis na górze
(format `## <wersja> — <data>`); publikacja bez wpisu dla swojej wersji się nie uda.

## 0.12.0 — 2026-12-30
- **Powód odrzucenia zadania:** po kliknięciu „Odrzuć” aplikacja pyta „Dlaczego odrzucasz to zadanie?”. Trzeba wybrać jeden z ośmiu powodów, a każdy ma pytanie pomocnicze. Od powodu zależy, po ilu dniach zadanie może wrócić.
- **Zakładka Feedback:** zgłoszenia do całej aplikacji (błąd, pomysł, pytanie, działa dobrze) z oceną 1–5. Lead i admin widzą wszystkie, zmieniają status i odpowiadają; specjalista widzi swoje i odpowiedzi. Tam też zestawienie powodów odrzuceń z komentarzami.
- „Problem jest, ale zalecenie jest złe” obniża trafność reguły w Kalibracji.
- **Chmura:** trzy poranne terminy zamiast jednego, bo GitHub potrafi pominąć zaplanowane uruchomienie. Jeśli mimo to cykl nie ruszy, włączony komputer z serwerem uruchomi go po 7:15.

## 0.11.3 — 2026-12-29
- **Status** pokazuje świeżość danych z chmury (wcześniej tylko dane pobrane na ten komputer, np. GA4 sprzed 14 dni).
- Codzienne pobieranie samo uzupełnia dziury po awarii albo wyłączonym komputerze (do 45 dni wstecz).
- Naprawiony licznik weryfikacji po podłączeniu Neon („1313 b/d”).
- Drugi komputer ze wspólną bazą (np. Mac) nie liczy rano własnych list, gdy robi to chmura.

## 0.11.2 — 2026-12-29
- Podłączanie wspólnej bazy (Neon) trwa sekundy zamiast kilkunastu minut — karty są kopiowane paczkami.
- Godziny cyklu, importów i przeliczeń są w czasie polskim (wcześniej pokazywały się o godzinę wcześniej).

## 0.11.1 — 2026-12-29
- **Mac: aktualizacja przez przeciągnięcie wreszcie działa od razu.** Nowa wersja serwera sama zamyka starszą, która działała w tle (wcześniej aplikacja łączyła się ze starą i pokazywała stary numer). Autostart przestawia się na nową kopię aplikacji.
- Aplikacja desktopowa pokazuje swój prawdziwy numer wersji (wcześniej zawsze 0.7.0).

## 0.11.0 — 2026-12-29
- **Chmura, etap 2 — wspólna baza (Neon):** Dane → „Wspólna baza (Neon)” → wklej adres bazy. Aplikacja kopiuje do niej użytkowników, karty, „Zrobione” i kalibrację, a adres przekazuje do chmury. Od następnego cyklu listy policzone w chmurze widać w aplikacji, a obsłużone karty widzi cykl. Surowe dane Ads i GA4 zostają poza bazą.
- Gdy działa chmura, komputer z serwerem nie wysyła już drugiego raportu mailowego, a przy wspólnej bazie nie liczy list drugi raz.
- Brak połączenia ze wspólną bazą jest opisany wprost. Awaryjny powrót do bazy na komputerze: `perfo-server --state-db-off`.

## 0.10.2 — 2026-12-29
- **REC-FEED-03 przestała zasypywać listę.** Reguła wymaga teraz realnej sprzedaży (min. 5 konwersji) i porównuje produkt ze średnią kampanii; produkty z jednej kampanii są na jednej karcie. Wcześniej trafiały do niej też produkty bez konwersji.
- Ponowne przeliczenie tego samego dnia zastępuje listę zamiast dublować karty; karty już obsłużone zostają.
- Karty zbiorcze dwóch różnych reguł w tej samej kampanii nie przesłaniają się nawzajem.
- **Chmura:** panel pokazuje „częściowy” i listę problemów, gdy przebieg się skończył, ale nie pobrał wszystkich źródeł, oraz czy wyszedł raport mailowy.
- **Chmura:** „Zaktualizuj ustawienia w chmurze” przenosi też odbiorców raportu, użytkowników i kalibrację (wcześniej tylko za pierwszym razem).
- Przeliczanie zużywa kilka razy mniej pamięci.

## 0.10.1 — 2026-12-29
- Naprawione pobieranie GA4: błąd „401 Request had invalid authentication credentials” pojawiał się po godzinie od połączenia konta Google, bo aplikacja nie odświeżała tokenu. Ponowne łączenie konta nie jest potrzebne.
- Instrukcja tokenu GitHub w panelu „Chmura” wymienia też wymagane uprawnienie **Workflows**.

## 0.10.0 — 2026-12-23
- **Chmura, etap 1 — poranny cykl bez włączonego komputera:** Dane → „Chmura” → „Przenieś do chmury”. Aplikacja zapisuje w Twoim **prywatnym** repo GitHub zaszyfrowane sekrety (ustawienia, klucze, połączenie Google, użytkownicy i kalibracja), workflow cyklu i uruchamia pierwsze pobranie 90 dni. Od tej chwili co rano GitHub Actions pobiera dane, przelicza listy, weryfikuje poprawki i wysyła raport; baza zostaje w wydaniu „data” tego repo. Status ostatniego przebiegu i przycisk „Uruchom cykl teraz” są w tym samym panelu.
- **Ochrona danych:** eksport podglądu web i ruchu do predykcji odmawia zapisu do publicznego repo (dane kont tylko do prywatnych).

## 0.9.0 — 2026-12-21
- **Serwer na VPS (P0-1):** nowa paczka „Serwer Linux” i instalacja jednym poleceniem na Ubuntu 24.04 / Debian 12 — HTTPS (Let's Encrypt), usługa działająca 24/7, poranny cykl o 7:00 bez włączonego komputera, codzienna aktualizacja o 6:30 z kopią bazy, zapora. Aplikacje na komputerach łączą się z serwerem przez „Zmień adres serwera”.
- Reset hasła na serwerze bez pulpitu: `sudo perfo-cli reset-password --email …` (nowe hasło i zdjęcie blokady). Link „Nie pamiętasz hasła?” za serwerem w sieci nie otwiera resetu — działa tylko na komputerze z serwerem.
- Blokada „pobieranie/przeliczanie” działa też między porannym cyklem a serwerem (osobne procesy).

## 0.8.2 — 2026-12-21
- Naprawiony „Błąd serwera” przy przeliczaniu listy w trakcie pobierania danych z Google Ads (baza była zajęta przez pobieranie dużego konta). Pobieranie, przeliczanie i poranny cykl idą teraz po kolei; gdy coś już trwa, aplikacja mówi to wprost zamiast pokazywać błąd.

## 0.8.1 — 2026-12-21
- **„Nie pamiętasz hasła? Ustaw nowe”** na ekranie logowania: na komputerze, na którym działa serwer, od razu otwiera ustawianie nowego hasła i zdejmuje blokadę konta po zbyt wielu próbach (na innych komputerach podpowiada, by poprosić administratora).
- Naprawiona niewidoczna ikona Perfo Daily w zasobniku Windows (plik ikony nie trafiał do instalatora).

## 0.8.0 — 2026-12-21
- **Ruch Apple dla aplikacji „Predykcja zakupów”:** po porannym cyklu serwer liczy wyświetlenia kart produktu, koszyki i zakupy z GA4 oraz wyniki Shopping/PMax i wyszukiwane hasła z Google Ads dla linii Apple (iPhone, AirPods, Apple Watch; urządzenia i akcesoria osobno) i wypycha agregat dzień × konto × linia do repo predykcji. Konfiguracja i jednorazowe pobranie historii premier: Ustawienia Google → „Predykcja zakupów”. CLI: `python -m app.cli predykcja-ruch --od 2025-08-01`.
- Token GitHub dla predykcji trzymany w Menedżerze poświadczeń (jak pozostałe sekrety); błąd eksportu widać w alercie porannego cyklu.

## 0.7.0 — 2026-12-17
- **Skrót dnia (P1-6):** na zakładce „Dziś” krótkie podsumowanie poranka — per konto najważniejsza sprawa, zmiana kosztu i przychodu vs średnia 7 dni, praca zespołu i wyniki weryfikacji. Pisze go Claude (gdy jest klucz API, bez danych osobowych), w przeciwnym razie szablon.
- **Raport mailowy (P1-6):** lista mailingowa w Dane → Raport mailowy (odbiorca może dostawać tylko wybrane konto), wysyłka automatycznie po porannym przeliczeniu, test na wybrany adres. Wymaga wpisania serwera poczty (SMTP) i hasła skrzynki.
- **Merchant Center (P1-2):** po wpisaniu ID Merchant Center w Kalibracji konta aplikacja codziennie pobiera dostępność i odrzucenia produktów (Merchant API) — karty „Feed” opierają się na nich zamiast na niepełnych danych z Ads. Nowa reguła: sprzedający produkt odrzucony w Merchant Center. **Po aktualizacji rozłącz i połącz ponownie konto Google** (nowe uprawnienie tylko do odczytu) i włącz „Merchant API” w projekcie Google Cloud.
- **Sekrety w magazynie systemowym (P2-2):** na Windowsie hasła, klucze API i token Google są przechowywane w Menedżerze poświadczeń zamiast w pliku `.env` — przeniesienie odbywa się samo przy pierwszym uruchomieniu. Na macOS plik z uprawnieniami tylko dla właściciela (Pęk kluczy po podpisaniu aplikacji).
- Automatyczne dodawanie nowych kolumn bazy przy aktualizacji (bez utraty danych).

## 0.6.0 — 2026-12-17
- **Performance Max (P1-1):** pobieranie grup plików (asset groups) z kosztami, konwersjami i siłą reklamy. Nowe reguły: słaba siła grupy przy dużym wydatku, grupa poniżej progu opłacalności, grupa wydająca bez konwersji, spadek ROAS grupy.
- **Historia zmian z Google Ads (P1-3):** pobierana codziennie (30 dni wstecz). Nowa reguła „spadek przychodu po zmianie w kampanii” — kto, kiedy i co zmienił, przychód 7 dni przed vs po. Weryfikacja karty pokazuje, czy po „Zrobione” w Ads faktycznie była zmiana (i czyja). Automatyczne zmiany Google są pomijane.
- **Uczciwsza weryfikacja (P2-4):** efekt poprawki jest korygowany o zmianę tej samej metryki u podobnych obiektów, których nikt nie ruszał (grupa kontrolna, min. 5 obiektów) — sezonowość i zmiany całego konta nie udają już sukcesu ani porażki. Nowy wynik: „pogorszenie”.
- **Ceny konkurencji (P1-4):** połączenie z monitoringiem cen x-komu (dopasowanie po SKU). Nowa kategoria kart „Cena”: produkt nierentowny w kampanii i droższy od najtańszej konkurencji o ponad 5% (z informacją, czy to promocja konkurenta). Ustawienia i ręczne pobranie: Dane → Ceny konkurencji.

## 0.5.0 — 2026-12-17
- **Kopie zapasowe bazy:** codziennie przed porannym przeliczeniem (7 ostatnich) i przyciskiem „Zrób kopię teraz” (Dane, admin). Dodatkowa kopia na dysk sieciowy/OneDrive: `BACKUP_COPY_DIR` w `.env`.
- **Dane demo:** ostrzeżenie na koncie z danymi demo i przycisk „Usuń dane demo” (usuwa tylko wygenerowane wiersze i karty z nich policzone). Generowanie demo jest zablokowane, gdy w bazie są prawdziwe dane.
- **Kalibracja konta** (Dane): cele ROAS/CPA z rzeczywistymi wartościami z 28 dni obok, edycja marż kategorii z progiem opłacalności, lista kategorii z największym kosztem do szybkiego dodania, dni promocji jako zakresy (`2026-11-24..2026-12-01`). Naprawione: zmiana numeru usługi GA4 z ekranu konta nie była zapisywana.
- **Alert o porannym cyklu:** baner dla leada/admina i powiadomienie w aplikacji desktopowej, gdy cykl skończył się błędem albo nie było udanego cyklu od ponad doby; lista konkretnych problemów.
- **Trafność reguł** (Reguły): dla każdej reguły ile kart było na liście, zrobionych, odłożonych, odrzuconych (z powodami), trafność i skuteczność po weryfikacji; reguły do przeglądu na górze.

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
