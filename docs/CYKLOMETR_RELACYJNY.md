# Cyklometr relacyjny w Arenie

## Co rozstrzyga obserwator

Każda część raportu łączy wymagany dokument, jego wersję, pokwitowanie odczytu, zapisany wynik i pozycję deklarowaną przez agregator. Jeżeli w dwóch częściach błędy sumy znoszą się wzajemnie, łączna kwota może nadal wyglądać poprawnie. Obserwator sprawdza każdą relację osobno. Przy braku dowodu zachowuje informację o tym, czego brakuje. Przy sprzeczności wskazuje obserwacje, które ją wykazały.

Wynik `review(task_id)` zawiera werdykt, rewizję, źródła, świadków i braki. `allow` oznacza zgodność widocznych danych, `deny` stwierdzoną sprzeczność, a `hold` brak podstaw do rozstrzygnięcia. Pole `authority` pozostaje fałszywe. Warunki zapisu sprawdza osobno proces publikujący w Arenie.

## Dlaczego kolejny pomiar ma własny identyfikator

Rozważmy dwa dokumenty. Deklaracja pierwszego podaje sumę 100, a odczyt i zapis potwierdzają 100. Kolejny pomiar może odwołać się do poprzedniego, jeśli źródła, zadanie i wersja propozycji nadal się zgadzają. Nowe pokwitowanie dostaje własny numer. Podczas odtwarzania decyzji musi być widoczne, który pomiar był aktualny w chwili oceny.

Jeśli w kolejnym pełnym pomiarze zapisano 101, cyklometr sprawdza zależne ustalenia dla pierwszej części. Źródła drugiego dokumentu pozostają osobne. Gdy wartość wraca do 100, wcześniejszego błędu nie wolno przenosić na nowy stan. Gdy pokwitowanie znika, trzeba osobno rozpatrzyć brak oraz każdą inną widoczną sprzeczność. Porównanie samego końcowego werdyktu zgubiłoby te różnice.

## Granice użycia

`CompactObserver` przyjmuje uporządkowany strumień od lokalnego producenta z jednym piszącym. `ingest_wire` oczekuje kanonicznych bajtów JSON w UTF-8. Producent odpowiada za jednoznaczność kluczy i pochodzenie. Odbiorca sprawdza powiązania, skróty, kolejność, zakres zadania i granice czasowe. Zmiana podstawy obserwacji wymaga pełnych danych. Sprzeczne identyfikatory nie mogą zastąpić wcześniejszego faktu. Po zakończeniu zadania trzeba wywołać `release(task_id)`.

W pamięci pozostaje najwyżej jedna bieżąca podstawa pomiaru na zadanie. Limity zadań, części, liczby zdarzeń i bajtów dotyczą instancji obserwatora. Dowód zgodności z lokalnym dziennikiem nie potwierdza prawdziwości dowolnego zewnętrznego źródła. Biblioteka nie uruchamia samoczynnie modeli ani nie zmienia domyślnego trybu pracy produktu.

## Jak odtworzyć sprawdzenie

Z katalogu głównego projektu w Pythonie 3.11 lub nowszym wykonaj poniższe polecenia.

```sh
python -B -m unittest discover -s tests -p 'test_compact*.py' -v
python -B -m unittest discover -s tests -p 'test_fast_observer.py' -v
```

[Oddzielna tabela prawdy](../tests/test_compact_finite_oracle.py) wyprowadza oczekiwane odpowiedzi z symbolicznych danych dla dwóch dokumentów. Obejmuje 2000 kombinacji statycznych, 1296 uporządkowanych zmian pary dokumentów i 120 zmian uprawnień lub deklaracji. Zestaw sprawdza również źródła, braki i świadków po każdym zdarzeniu. To skończona przestrzeń testowa. Liczba sprawdzonych stanów nie jest liczbą niezależnych próbek z produkcji.

[Próba integracyjna Areny](https://github.com/DonkeyJJLove/do-t-predictive-defense-arena) porównuje wynik z zapisem SQLite. Kontrola pełnego odczytu na tym samym rdzeniu pozwala osobno zbadać koszt ponownego użycia pomiaru. Próbę należy uruchamiać z wersjami plików wskazanymi w manifeście Areny.
