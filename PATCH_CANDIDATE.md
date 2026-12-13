# Kandydat do poprawki: zamykanie przeciążonego połączenia

Status: **PATCH_CANDIDATE**. Formalna kwalifikacja tego zmienionego źródła: **NOT_RUN**. Bazą jest opublikowana wersja 0.1.1, commit [b16acd6](https://github.com/DonkeyJJLove/ai-observability-cyclometer/commit/b16acd67ff8fd13b455e5afb45b28d9acf9f9946). Wynik v2 17/17 oraz pomiary Bielika pozostają przypisane do tamtego zamrożenia. Ta gałąź zawiera proponowaną naprawę transportu i jej testy; nie stanowi nowego kwalifikowanego wydania 0.1.2.

## Problem i zmiana

Pierwszy [przebieg GitHub Actions](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49165447092) zaliczył oba warianty Ubuntu, ale na Windows 3.11 oraz 3.13 test przeciążenia zakończył się WinError 10053 podczas odbierania odpowiedzi. Każdy wariant Windows uruchomił 106 testów: 104 zaliczone, jeden błąd oraz jedno zamierzone pominięcie ścieżki POSIX. Wcześniejszy wynik natywny na MOON pozostaje odrębnym, historycznym pomiarem.

Dotychczasowa ścieżka wysyłała 503 i zamykała połączenie przed odczytaniem napływającego żądania. Poprawka stosuje zakończenie wysyłania przez SHUT_WR, a następnie ograniczony odczyt odrzucanych danych. Jeden termin 0,25 s obejmuje wysłanie i odczyt; odczyt ma limit 64 KiB, porcje do 4096 bajtów, oczekiwanie do 0,05 s i kontrolę zatrzymania. Semafor, limit aktywnych handlerów i zakaz przekazania odrzuconego żądania pozostają zachowane. Nie powstaje dodatkowy handler ani wątek.

Jest to ograniczona próba uporządkowanego zamknięcia. Klient przekraczający limit czasu lub bajtów nadal może otrzymać przerwane połączenie. Termin dotyczy operacji sieciowych po zapisaniu zdarzenia odmowy; nie ustanawia nowej gwarancji czasu działania dowolnego event_sink. Problem przedwczesnego zamknięcia i etapowe zamykanie opisuje [RFC 9112, sekcja 9.6](https://www.rfc-editor.org/rfc/rfc9112.html#name-tear-down). Nie wykonano przechwytywania pakietów, więc konkretny pakiet RST nie jest wynikiem pomiarowym tego badania.

## Weryfikacja poprawki

Zachowano pierwotną asercję wymagającą odpowiedzi 503. Nowy test rzeczywistego połączenia synchronizuje nadejście żądania po zakończeniu wysyłania przez serwer i wymaga kompletnej odpowiedzi, poświadczonej odmowy oraz zachowania pojedynczego żądania backendu. Drugi test sprawdza wspólny termin, limit bajtów i zatrzymanie.

Lokalny zestaw Linux uruchomił i zaliczył **108 testów**; [pełny log](validation/evidence/patch-candidate/linux-unit-tests.txt) zapisuje interpreter i wynik. Aktualna macierz GitHub Actions przy commicie tej gałęzi weryfikuje Windows i Ubuntu z Pythonem 3.11 oraz 3.13. Jej wynik dotyczy testów funkcjonalnych, strukturalnego modelu rozwojowego i higieny plików. Nie zastępuje nowej kwalifikacji modelowej. W tym etapie nie wykonywano nowych wywołań Bielika ani zmieniania progów publikacji.
