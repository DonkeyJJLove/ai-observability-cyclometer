# Obsługa produktu

## Wersja i zachowana historia kwalifikacji

Wersja `0.1.1` realizuje protokół `aioc-conditional-observability-v2`. Pełny, niezmieniony wynik kwalifikacji v1 jest zachowany w `validation/evidence/history/v1`. Jego decyzja pozostaje `NO_PUBLISH`: test strukturalny objął poprawnie 864 stany, a porównywane ramiona zużyły 17 076 tokenów wejściowych dla pełnego kontekstu i 13 087 dla kontekstu predykcyjnego, czyli około 23,36027% mniej. To nie zniosło błędów jakości: aktywna ocena cytowała nowo pozyskane zdarzenia w ustaleniu, lecz jej oceniana decyzja śledzenia wskazała wcześniejsze zdarzenie; ustalenia w parze dotyczącej automatyzacji cytowały numery sekwencji zamiast identyfikatorów zdarzeń.

Korekta obsługi odpowiedzi i wyboru dowodów nie zmienia oceny v1. Jego materiał ma odtąd rolę `RETIRED_RELEASE_VALIDATION_DEVELOPMENT_ONLY`: może służyć rozwojowi, ale nie ponownej kwalifikacji wydania. V2 zachowuje identyczne 17 bramek, co najmniej trzy kompletne pary, próg 20% oszczędności tokenów wejściowych oraz wszystkie wymagania jakości i reguły punktacji.

Zbiór rozwojowy pozostaje bez zmian: horyzont dwóch żądań i 96 stanów. Nowy holdout strukturalny ma horyzont czterech żądań i `3 × 2^4 × 3 × 4 × 3 = 1728` stanów. Jest rozłączny z pełnymi wykonaniami horyzontu trzech żądań z v1; współdzielenie prefiksów i semantyki generatora nadal pozostaje jawne. W czasie przygotowania tej rewizji holdout v2 nie był uruchamiany.

## Instalacja i stan

Wersja wymaga Python 3.11 lub nowszego z modułem SQLite. Runtime korzysta z biblioteki standardowej; zbudowanie pakietu wymaga setuptools. Instalacja `python -m pip install .` może pobrać narzędzie budowania. Sam produkt nie pobiera modeli ani zbiorów danych. W środowisku offline zbuduj i zachowaj wheel oraz użyj `python -m pip install --no-index --no-deps PATH_TO_WHEEL`.

Źródła, środowisko Python i katalog stanu mają osobne role. Repozytorium zawiera kod oraz jawne przykłady. Stan zawiera SQLite, klucze, token API, konfigurację, kursory i budżet wywołań. Katalog stanu musi pozostać prywatny i poza publikacją. Kod nie wypisuje utworzonych sekretów.

`--state` jest globalną opcją i występuje **przed** podkomendą:

```text
python -m ai_observatory --state PATH init --model-url http://127.0.0.1:18772/v1 --model bielik-research-q8
python -m ai_observatory --state PATH status
```

Ponowne `init` odmawia nadpisania istniejących kluczy. Nie usuwaj częściowego stanu, jeśli zawiera już dowody. Najpierw ustal, które pliki zostały utworzone, zachowaj ich kopię i wybierz nowy katalog dla niezależnego uruchomienia.

## Usługa operatora

`serve` działa na pierwszym planie. `Ctrl+C` zatrzymuje odczyty i zamyka usługę. Windows może użyć dostarczonych skryptów:

```powershell
.\scripts\Start-AIObservatory.ps1 -Python .\.venv\Scripts\python.exe -State E:\AIObservatoryState -Port 18880
.\scripts\Stop-AIObservatory.ps1 -Python .\.venv\Scripts\python.exe -State E:\AIObservatoryState
```

Start tworzy oddzielny proces, prywatne logi standardowego wyjścia i błędów oraz pokwitowanie `service.json`. Skrypt zwraca sukces dopiero po zobaczeniu stanu `ready` z właściwym PID. Gdy gotowość jest niepotwierdzona, odczytaj te pliki; nie uruchamiaj wielokrotnie kolejnych kopii. Blokada systemowa zapobiega dwóm usługom na tym samym stanie i zwalnia się po zakończeniu procesu. `stop` korzysta z własnego, uwierzytelnionego API; nie zabija obcych procesów według numeru portu.

To zarządzany proces użytkownika. Skrypt nie rejestruje automatycznie usługi Windows, zadania przy starcie systemu ani jednostki systemd. Włączenie autostartu wymaga przypisania odpowiedniego konta operatora i trwałej ochrony stanu. Po restarcie komputera uruchom polecenie start ponownie lub użyj własnego nadzorcy procesu z tą samą konfiguracją.

Stan jest związany z tożsamością systemową, która go utworzyła. Na Windows prywatna, chroniona DACL dopuszcza tę tożsamość, SYSTEM i administratorów, a kontrola właściciela nadal wymaga właściwego konta procesu. Polecenia CLI i start/stop uruchamiaj jako właściciel stanu. Stan utworzony przez usługę SYSTEM nie staje się automatycznie stanem zalogowanego użytkownika. Panel i uwierzytelnione API obsługują działającą usługę; dostęp do tokenu musi pozostać kontrolowany. Nie zmieniaj uprawnień całego katalogu nadrzędnego ani nie przejmuj obcego stanu jako sposobu uruchomienia.

API i proxy nasłuchują na IPv4 loopback. Backend modelu również musi być lokalny. Porty 18880 i 18881 są domyślne; zajętego portu program nie przejmuje. Nie wystawiaj tej konfiguracji bezpośrednio do Internetu. Zdalny kolektor wymaga osobnego, uwierzytelnionego transportu i jawnego projektu granicy zaufania.

## Ciągły odczyt i analiza

```text
python -m ai_observatory --state PATH serve --watch PATH_TO_JSONL --analyze-every 60
```

Odczyt dopisywanego pliku czeka na pełny rekord zakończony nową linią. Jednorazowe `ingest` traktuje końcowy, kompletny fragment EOF jako zamknięty rekord. Po restarcie zachowany kursor zapobiega powielaniu danych; ponowny odczyt po awarii pomiędzy zapisem a zatwierdzeniem kursora daje idempotentne duplikaty. Obrót przez zmianę nazwy jest zalecany. Bardzo szybkie skrócenie i odtworzenie pliku z identycznym początkiem może umknąć odczytowi okresowemu.

`--analyze-every` jest domyślnie zerem. Wartość dodatnia musi wynosić co najmniej 10 sekund. Automatyczna analiza przetwarza ograniczone okna nowych sekwencji i potwierdza w trwałym kursorze tylko koniec przetworzonej strony. Zdarzenie dopisane podczas inferencji pozostaje do następnej strony, także po restarcie. Same wewnętrzne pokwitowania nie uruchamiają kolejnej sprawy. Filtr operatora w ręcznej analizie nie jest automatycznie przenoszony do pętli. Błąd odczytu lub analizy pozostaje w stanie zdrowia. Pętla odczytu zakończona błędem nie ma ukrytej nieskończonej pętli restartów: usuń przyczynę i uruchom usługę ponownie.

`max_analysis_rows` i `max_observation_rows` w prywatnym `config.json` określają domyślne limity. Edytuj konfigurację przy zatrzymanej usłudze i uruchom ją ponownie. Zmiana modelu lub konfiguracji nie dziedziczy wyników wcześniejszej walidacji. API ogranicza stronę zdarzeń do 1000 rekordów; magazyn do 5000. Duży plik można importować kolejnymi porcjami tym samym poleceniem i kursorem.

## Koszt i błędy modelu

Limit `calls_per_hour` jest trwały, liczony według godzin UTC i rezerwowany przed próbą wywołania. Maksymalnie dwie rundy doboru obserwacji i jedna ocena końcowa mogą kosztować trzy wywołania na sprawę. Błędy, nieprawidłowy JSON, nieznane cytowania, przekroczenie czasu i brak raportu usage są widoczne. Program nie ponawia automatycznie zakończonego wywołania.

`model-budget.json` przechowuje liczbę prób i sumę tokenów, które faktycznie zgłosił serwer. Nie resetuj tego pliku dla uzyskania korzystniejszego pomiaru. `model_used=false` lub `degraded=true` oznacza ograniczenie udziału modelu; deterministyczne dowody nadal pozostają dostępne. Kod wyjścia ręcznej analizy wynosi 2 przy takim ograniczeniu, chyba że operator jawnie wybrał `--no-model`.

Jeżeli pełny wymagany kontekst przekracza budżet, produkt ujawnia ograniczenie zamiast milcząco odcinać końcówkę. Zawęź okno lub filtr, zachowując poprzednią sprawę. Limit rekordów nie jest gwarancją limitu tokenów: duże `attributes`, szablon czatu i tokenizer modelu wpływają na rozmiar. Początkowa wartość wynosi 20 rekordów. `analyze --after-seq N` umożliwia ręczne przejście do następnego okna. Predykcja nie usuwa przyjętych danych z SQLite i nie usprawiedliwia pominięcia nowej, nieznanej zmiany.

## Kopia, eksport i checkpoint

```text
python -m ai_observatory --state PATH checkpoint --output CHECKPOINT.json
python -m ai_observatory --state PATH verify --checkpoint CHECKPOINT.json
python -m ai_observatory --state PATH export --output EVENTS.jsonl
python -m ai_observatory --state PATH backup --output EVENTS_BACKUP.sqlite3
```

Pliki wyjściowe muszą być nowe. Eksport ma ustalony sufit sekwencji. Kopia bazy korzysta z mechanizmu backup SQLite, więc nie kopiuje niespójnego zestawu plików WAL. Kopia nie zawiera kluczy. Do pełnego odtworzenia zachowaj osobno chronione `integrity.key`, `producers.json`, konfigurację i kursory. Zatrzymaj usługę, odtwórz kompletny spójny stan w prywatnym katalogu, uruchom `verify` z zachowanym checkpointem, następnie włącz odczyt.

Przenieś checkpoint do niezależnego, chronionego miejsca, gdy wymagana jest detekcja obcięcia końca historii. Weryfikacja samej bieżącej bazy nie rozpozna każdej utraty końcowych rekordów. Klucz HMAC daje jego posiadaczowi możliwość tworzenia poświadczeń; nie jest to podpis z niezależnym publicznym weryfikatorem.

Retencja nie kasuje się automatycznie. Kontroluj miejsce na dysku i twórz kolejne, oddzielnie checkpointowane stany według polityki operatora. Ta wersja nie deklaruje dostępności klastra ani automatycznego odtwarzania po utracie dysku.

## Próba natywna z rzeczywistym AI

Po przeglądzie i zamrożeniu źródeł uruchom **raz** z nowym katalogiem poza repozytorium:

```text
python -B validation/native_product_acceptance.py --output-dir NEW_PRIVATE_DIRECTORY --wording-review EXTERNAL_WORDING_REVIEW.json --development-disclosure EXTERNAL_DEVELOPMENT_DISCLOSURE.json --analyst-url http://127.0.0.1:18772/v1 --analyst-model bielik-research-q8 --observed-url http://127.0.0.1:8772/v1 --agent-steps 4 --fixture-rows 20 --max-model-calls 13 --max-tokens 512 --timeout 60
```

Próba v2 tworzy nowy identyfikator uruchomienia, nowe identyfikatory sesji i obserwowanych zdarzeń oraz rzeczywiście wykonuje nowe działania modelu obserwowanego. Nie kopiuj danych ani odpowiedzi z v1 do nowego korpusu kwalifikacyjnego. Historia w `validation/evidence/history/v1` pozostaje zachowanym wynikiem negatywnym; bieżące dowody muszą wskazywać wersję `0.1.1` i protokół v2. Samo przygotowanie protokołu, testy rozwojowe i zmiana numeru wersji nie są uruchomieniem holdoutu ani zgodą na publikację.

Zewnętrzny dokument przeglądu słownictwa wiąże skróty README, kontraktu produktu, SECURITY oraz wszystkich bieżących plików `docs/*.md`. Musi mieć `schema_version=1`, `status=APPROVED_FOR_CONDITIONAL_RELEASE`, `reviewer_scope=integration-review-not-external-audit` i dokładną mapę `files` ze skrótami SHA-256. To przegląd integracyjny zakresu twierdzeń, nie niezależny audyt. Dokument kosztów rozwoju ma `schema_version=1`, `scope=development-only-not-holdout`, `publication_authorized=false` oraz listy `completion_attempts`, `capacity_checks` i `engineering_failures`. Zachowuje także odrzucone odpowiedzi, błędy środowiska i próby przekraczające kontekst. Żaden wynik rozwojowy nie podwyższa oceny końcowego holdoutu.

Harness zamraża protokół przed wytworzeniem danych i manifest korpusu przed porównaniem ramion. Tworzy wyłącznie własne pliki, dwa tymczasowe backendy oraz ruch należący do tego uruchomienia. Model obserwowany wybiera działania z zamkniętego, odczytowego katalogu; Bielik rzeczywiście analizuje ich dowody. Nazwa pliku modelu nie służy do ustalania hierarchii inteligencji.

Powtarzalny korpus porównawczy jest jawną, kontrolowaną próbką usługi: zawiera wykonane lokalnie obserwacje HTTP oraz rzeczywiste zdarzenia modelu. Nie jest przekrojem wszystkich logów MOON ani produkcyjnym rozkładem incydentów. Rozdzielczość jego czasu, udział powtórzeń i kontrola nowości muszą pozostać w raporcie. Nie uśredniaj ukrycie nieudanych prób i nie zastępuj ich korzystniejszym wynikiem.

`private/` zawiera komplet wejść, sekretów testowego stanu i surowych pokwitowań; nie trafia do GitHub. `public-summary.json` jest przeznaczony do przeglądu i publikacji po spełnieniu bramek. Zachowanie prywatnego materiału umożliwia kontrolę skrótów i ocen bez ujawniania kluczy. Negatywna bramka wymaga nowej wersji, nowego protokołu i nieużytego holdoutu, jeżeli ma być powtórzona jako walidacja wydania.
