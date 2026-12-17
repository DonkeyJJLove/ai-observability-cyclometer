# AI Observability Cyclometer

**Lokalny system obronnej obserwowalności procesów z AI.** Przyjmuje logi, wiąże zdarzenia z komponentami i śladami wykonania, analizuje powtarzalne relacje, a lokalnemu analitykowi AI pozwala dobrać brakujące obserwacje. Każda sprawa zachowuje dowody, granice rozstrzygnięcia i koszt rzeczywistych wywołań modelu.

Autor: **Sebastian Wieremiejczyk / DonkeyJJLove**. Python 3.11+, Windows i Linux, bez zewnętrznych zależności wykonawczych. Bielik działa przez lokalny interfejs zgodny z `/v1/chat/completions`. System obejmuje CLI, uwierzytelnione API, panel operatora, odczyt dopisywanych plików i lokalny load balancer z markerami.

[Cyklometr relacyjny i próba w Arenie](docs/CYKLOMETR_RELACYJNY.md) opisuje sposób łączenia deklaracji z pomiarem, ponowne użycie pokwitowania oraz testy zmian wartości i pochodzenia danych.

## Cel i pytania operacyjne

Projekt tworzy lokalnemu analitykowi AI lepsze warunki rozpoznawania procesów: wiąże obserwacje z ich producentami, komponentami i śladami, zachowuje podstawę ustaleń oraz udostępnia kontrolowane odczyty uzupełniające. Operator może dzięki temu sprawdzić:

- **Jakie jest pochodzenie zdarzenia?** Czy istnieje poświadczenie skonfigurowanego producenta AI, czy dostępna jest jedynie wskazówka behawioralna?
- **Jakie działania należą do tej samej sprawy?** Które ślady, sesje, komponenty i deklarowane zależności są powiązane, a gdzie brakuje dowodu lub występuje niespójność?
- **Czego jeszcze trzeba się dowiedzieć?** Jaki dodatkowy odczyt z dozwolonego katalogu może pomóc rozstrzygnąć sprawę?
- **Na czym opiera się odpowiedź i ile kosztowała?** Które zdarzenia zacytowano, które szczegóły pozostawiono poza kontekstem modelu i jakie rzeczywiste wywołania wykonano?

Słabszy obliczeniowo analityk może wykorzystać identyfikatory rzeczywistych przejść, poświadczone pochodzenie i kontekst relacji. Jeżeli dwa wykonania pozostawiają identyczny zwykły log, dodatkowy kanał obserwacji może ujawnić ich rozstrzygającą różnicę. Ocenę wartości nowych danych, ocenę reprezentacji tych samych danych i ocenę kosztu całego układu przeprowadza się oddzielnie. Pełny tracing z równoważnymi dowodami może dostarczyć tych samych odpowiedzi.

## Wspólna metoda i rola repozytoriów

**Kanoniczne źródło metody: [Predykcyjna obserwowalność — metoda, warsztat i kwalifikacja](https://github.com/DonkeyJJLove/writeups/tree/master/badania/predictive-observability).** Wspólny pakiet we `writeups` opisuje analizę procesów, dobór rozstrzygających obserwacji, budowę metastruktury i sprawdzanie jej przewagi. Zawiera rozwinięcie metody (`METODOLOGIA.md`), warsztat jej zastosowania (`WARSZTAT.md`) oraz zasady oceny (`KWALIFIKACJA.md`). Ten README prowadzi przez produkt, jego uruchomienie i dowody dla konkretnych wersji.

**AI Observability Cyclometer** jest aplikacją do instrumentacji i analizy własnych procesów z AI: łączy lokalny load balancer, pochodzenie zdarzeń, analizę relacji, dobór obserwacji przez model oraz pokwitowania spraw. To miejsce integracji mechanizmów i oceny ich działania w całym układzie.

**[DO-T Log Observatory](https://github.com/DonkeyJJLove/do-t-log-observatory)** bada granice redukcji obserwacji w zastanych logach HDFS i OpenSSH. **[DO-T Semantic Cyclometer](https://github.com/DonkeyJJLove/do-t-semantic-cyclometer)** bada obserwowalność stanów ukrytych w pomiarach fizycznych: relacje między pomiarami, rozróżnianie błędu czujnika i przecieku, warunkowe drugie okno obserwacji oraz transfer między stanowiskami. Wspólne są kontrakty obserwacji, metastruktury i kwalifikacji; każdy projekt zachowuje własną domenę, implementację, dane, protokoły i wyniki. Wynik jednego projektu nie stanowi automatycznie kwalifikacji pozostałych.

**[0n](https://github.com/DonkeyJJLove/0n)** służy do modelowania metaprzestrzeni, relacji i wariantów reprezentacji. Wspólna metoda pozwala przechodzić od takiego modelu do pytań, par nierozróżnialnych i planu pomiarów. Relacja modelowa wymaga odrębnego potwierdzenia w obserwowanym środowisku.

**Jak odróżnić zgodę modeli od niezależności źródeł?** W [studium MOON ŁOŚ 16.0.3 DEV](https://github.com/DonkeyJJLove/writeups/blob/6aa64144911dbd9f4137e67bf0a5edaaf8ccc875/badania/predictive-observability/MOON-LOS-16.0.3-DEV.md) dwa modele otrzymują ten sam zestaw dowodów. Jeżeli oba przywołają nieistniejący pomiar, odrzuć oba uzasadnienia. Gdy wskażą ten sam poprawny odczyt, zapisz dwie opinie i jedno źródło. Porównując wyjaśnienia, sprawdź też, czy dotyczą tego samego pytania i tej samej chwili. To propozycja kontroli pochodzenia dowodów. Użyteczność podpowiedzi wymaga osobnego badania w każdym projekcie.

## Mapa metawarstw i obecny zakres produktu

Oznaczenia M0–M6 odnoszą się do wspólnej metody. Poniższa mapa pokazuje mechanizmy aplikacji 0.1.2 i granice ich interpretacji. Osobne mechanizmy laboratoryjne opisano w sekcji badań.

| Warstwa | Mechanizm w produkcie | Granica rozstrzygnięcia |
| --- | --- | --- |
| **M0 — instrumentacja** | Lokalny load balancer nadaje markery i zapisuje obserwacje trasy; instrumentowany producent dostarcza własne zdarzenia. | Marker trasy poświadcza obserwację proxy; sam nie potwierdza udziału AI ani prawa do działania. |
| **M1 — pochodzenie i integralność** | Weryfikacja producentów oraz uwierzytelnione pokwitowania wiążą zdarzenia i zapisane materiały. | Zaufanie zależy od instrumentacji i kluczy; poprawny podpis nie gwarantuje prawdziwości dowolnej interpretacji. |
| **M2 — relacje** | Ślady, sesje, `parent_id` i komponenty pozwalają zestawiać powiązania oraz wskazywać braki i niespójności. | Deklarowane powiązanie wymaga podstawy w obserwacjach; sam timestamp nie odtwarza zależności semantycznej lub przyczynowej. |
| **M3 — ramy semantyczne** | Zdarzenia otrzymują reprezentację obejmującą ich właściwości, pochodzenie i kontekst relacyjny. | Dokładne powtórzenia ram nie są jeszcze ogólnym mechanizmem współdzielenia schematu przy dowolnie zmiennych wystąpieniach. |
| **M4 — predykcja zbędności** | Prognoza powtórzenia i kontrola nowości pozwalają ograniczać szczegóły kontekstu LLM. | Wszystkie pozyskane rekordy nadal przechodzą kontrolę; oszczędność kontekstu nie oznacza oszczędności odczytów źródłowych. |
| **M5 — dobór obserwacji** | Bielik może wskazać dodatkowy odczyt z ograniczonego katalogu, przy zadanym budżecie i liczbie rund. | Jest to kontrolowane uzupełnianie sprawy; pełna adaptacyjna polityka obserwowania środowiska wymaga osobnej kwalifikacji. |
| **M6 — obserwacja obserwatora** | Sprawa zachowuje cytowania, odczyty, certyfikat kontekstu i ślady kosztu wywołań modelu. | Materiał audytowy pozwala oceniać metodę; sam nie dowodzi automatycznego doskonalenia metastruktury. |

Laboratorium zawiera prototyp trwałej pamięci motywów i kodowania wspólnej struktury z wartościami wystąpień. Ich wpływ na koszt i wynik operacyjny wymaga odrębnej kwalifikacji; obecność tych mechanizmów nie oznacza wykazanej przewagi w pełnym pojedynku modeli.

## Stan kodu, badań i wydania

**Kod w `main`: wersja 0.1.2.** [PR #1](https://github.com/DonkeyJJLove/ai-observability-cyclometer/pull/1) został scalony do `main`. [Weryfikacja po scaleniu](validation/evidence/maintenance-0.1.2/README.md) dokumentuje 4/4 warianty końcowego CI i sprawdzoną instalację na MOON. [Stan po publikacji](validation/evidence/POST_PUBLICATION_STATUS.md) zachowuje historię wykrycia i naprawienia problemu na Windows.

**Historyczna kwalifikacja: wersja 0.1.1.** Wyniki 17/17 bramek i 21,23% redukcji tokenów dotyczą zamrożenia przy commicie `b16acd67ff8fd13b455e5afb45b28d9acf9f9946`; nowa kwalifikacja modelowa ma status **NOT_RUN**. [Opis mechanizmów z diagramami](validation/evidence/Mechanizmy_obserwacji_i_powstawanie_przewagi.md) przedstawia mechanizmy i zakres interpretacji wyników.

**Laboratorium badawcze jest zintegrowane w `main`: [PR #2](https://github.com/DonkeyJJLove/ai-observability-cyclometer/pull/2) został scalony 14 grudnia 2026 r.** Obejmuje kontrolowane procesy, protokół pojedynku operacyjnego, trwałą pamięć motywów i rozwój metastruktury. Materiały zachowują własne rewizje, wyniki i ograniczenia. Pełna kwalifikacja operacyjna pozostaje **NOT_RUN**, a ranking zdolności modeli **NOT_CALIBRATED**. Scalenie laboratorium nie włącza automatycznych blokad do aplikacji 0.1.2.

[Metaprompt wykonawczy](docs/METAPROMPT_BADAN_ADAPTACYJNYCH.md), [protokół pojedynku](docs/OPERACYJNY_POJEDYNEK.md) i [ewolucja metastruktury](docs/EWOLUCJA_METASTRUKTURY.md) określają zadania oraz domenowe warunki oceny. [Instrukcja laboratorium](labs/adaptive_observability/README.md) prowadzi przez odtworzenie, [raport historycznej kampanii](validation/evidence/adaptive-lab/README.md) zachowuje jej zakres, a [pamięć i termin reakcji](docs/PAMIEC_I_TERMIN_REAKCJI.md) opisują checkpointy, kodowanie struktur oraz wyścig ze skutkiem.

Historyczna kampania HTTP nie wykonywała wywołań LLM. Późniejsza [kalibracja formatu](validation/evidence/metastructure-20261214/development/model-calibration-2/summary.json) zawiera cztery rzeczywiste wywołania, trzy odpowiedzi `ok` i jedną uciętą. To kalibracja formatu, a nie pełny pojedynek modeli.

**Warunek wydania:** publikację dopuszcza dopiero komplet bramek z [PRODUCT_RELEASE_GATES.json](PRODUCT_RELEASE_GATES.json). Samo uruchomienie aplikacji, liczba testów ani dowód na skończonym modelu nie stanowią spełnienia wszystkich warunków wydania. Wyniki należy czytać wraz z zamrożonym protokołem, zakresem danych i rejestrem niepowodzeń. [Opis dowodu](docs/STRUCTURAL_ADVANTAGE.md) wyjaśnia dokładnie, co można rozstrzygnąć.

Materiał uzasadniający dopuszczenie danej wersji musi znajdować się w [validation/evidence](validation/evidence/): wynik natywny, zamrożenie źródeł, certyfikat strukturalny i jawne ograniczenia. Brak takiego materiału lub bramka inna niż PASS oznacza, że danej wersji nie wolno przedstawiać jako dopuszczonego wydania.

## Praktyczne zastosowania

**Nadzór nad własnymi agentami AI i ich śladami.** Zarejestrowany producent wiąże podpisane zdarzenia z konkretnym komponentem. Obserwacje proxy i deklarowane zależności pozwalają zestawiać przejścia między usługami. Brak rodzica, niespójny marker albo zmiana deklarowanego komponentu zostają wskazane wraz z identyfikatorami dowodów. Sam napis „AI” w logu nigdy nie wystarcza do potwierdzenia pochodzenia.

**Oszczędzanie uwagi i kontekstu modelu.** Predyktor relacji rozpoznaje dokładne, wcześniej przewidziane powtórzenie. Kontrola nowości sprawdza aktualny rekord, zanim powtarzalny szczegół może zniknąć z kontekstu LLM. Oryginał przyjętego, znormalizowanego zdarzenia pozostaje w magazynie, a kontrola pochodzenia i relacji obejmuje wszystkie pozyskane rekordy. Zmienione dane, nieznane podpisy, anomalie i potrzebne cytowania pozostają widoczne. Przy braku potwierdzonej oszczędności wybierany jest pełny kontekst.

**Wyjaśnianie nierozstrzygniętej sprawy.** Bielik otrzymuje zamrożone okno i dozwolony katalog dodatkowych odczytów. Może poprosić o dalszą część znanego śladu, sesję, historię aktora lub aktywność komponentu. Program ogranicza zakres, liczbę rekordów i rund. W sprawie zostaje zapisane, co model zaproponował, co odczytano oraz które nowe dowody wykorzystała ocena.

**Audyt zmian i deklarowanego łańcucha komponentów.** Import CycloneDX lub SPDX wiąże deklarowany skład i zależności z uwierzytelnionym pokwitowaniem. Zmiana zapisanej sprawy lub SBOM po zatwierdzeniu narusza ten związek. SBOM pozostaje deklaracją; do potwierdzania faktycznie uruchomionego pliku potrzebne jest osobne, wiarygodne źródło pomiaru.

## Szybkie uruchomienie

Poniższe polecenia wykonaj w katalogu źródeł. Utworzenie środowiska nie pobiera modelu. Do analizy AI potrzebny jest już uruchomiony lokalny serwer; przykład MOON używa Bielika na porcie 18772.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m ai_observatory --state E:\AIObservatoryState init --model-url http://127.0.0.1:18772/v1 --model bielik-research-q8 --calls-per-hour 60
.\.venv\Scripts\python.exe -m ai_observatory --state E:\AIObservatoryState sbom examples\sample.cdx.json
.\.venv\Scripts\python.exe -m ai_observatory --state E:\AIObservatoryState ingest examples\events.jsonl --format jsonl
.\.venv\Scripts\python.exe -m ai_observatory --state E:\AIObservatoryState serve --port 18880
```

Otwórz `http://127.0.0.1:18880` na tym samym komputerze. Panel prosi o token z prywatnego pliku `E:\AIObservatoryState\api-token.txt`. Nie wklejaj go do zgłoszeń, repozytorium ani rozmowy. Token pozostaje w pamięci sesji tej karty przeglądarki do jej zamknięcia lub wyczyszczenia.

Na Linuxie użyj `python3 -m venv .venv` oraz `.venv/bin/python` zamiast ścieżki Windows. Katalog stanu umieść poza źródłami, np. `/home/operator/ai-observatory-state`. Po instalacji działa również polecenie `ai-observatory` z tego środowiska.

Bez modelu można uruchomić `serve --no-model` lub `analyze --no-model`. Sprawa jednoznacznie pokazuje wtedy brak udziału AI. Ten tryb nie spełnia bramki rzeczywistej analizy przez Bielika.

## Podłączenie logów i markerów

Jednorazowy import oraz stały odczyt korzystają z trwałego kursora. Czytany jest wyłącznie jawnie podany plik. Polecenie `ingest` obsługuje również tekst, a `--mapping` przyjmuje mapowanie zagnieżdżonych pól JSON.

```powershell
.\.venv\Scripts\python.exe -m ai_observatory --state E:\AIObservatoryState serve --watch E:\AppLogs\service.jsonl --backend http://127.0.0.1:19001 --backend http://127.0.0.1:19002 --proxy-port 18881
```

Backendy muszą już należeć do operatora i działać lokalnie. Proxy wybiera backend, zastępuje niezaufane nagłówki korelacji własnymi markerami i zapisuje poświadczone metadane żądania oraz odpowiedzi. Treści żądań, odpowiedzi, ciasteczka i tokeny dostępu nie trafiają do jego logów. Ruch aplikacji skieruj na `http://127.0.0.1:18881`. API operatora i proxy używają oddzielnych portów.

Rejestracja producenta jest jawną decyzją operatora:

```powershell
.\.venv\Scripts\python.exe -m ai_observatory --state E:\AIObservatoryState producer agent-alpha --kind ai --component agent-alpha
.\.venv\Scripts\python.exe -m ai_observatory --state E:\AIObservatoryState analyze --session session-001 --limit 20 --rounds 2 --observation-budget 500
```

Klucz z `producer-credentials\agent-alpha.json` przekazuje się wyłącznie właścicielowi instrumentowanego komponentu. [Przykład integracji](docs/INTEGRATION.md) pokazuje podpisywanie po normalizacji. Marker proxy poświadcza obserwację trasy; **nie staje się dowodem AI ani uprawnieniem do wykonania akcji**.

## Jak czytać wynik

Sprawa zawiera niezmienny zakres obserwacji, deterministyczne ustalenia, cytowania `event_id`, odczyty dodatkowe, ślady wywołań modelu i certyfikat kontekstu. `model_used=true` oznacza przyjętą, zweryfikowaną pod względem struktury i cytowań odpowiedź lokalnego modelu. Nie oznacza, że każda jej interpretacja jest bezbłędna.

Pola `tracking_decisions` są sprawdzane oddzielnie: każdy wskazany aktor, komponent, ślad i stan pochodzenia muszą odpowiadać rzeczywistemu, zacytowanemu zdarzeniu. Jeden błędny element odrzuca cały zadeklarowany zestaw. Wypowiedź w swobodnym języku pozostaje interpretacją; nie zastępuje takiego rozstrzygnięcia i nie jest objęta dowodem pewności.

| Ocena pochodzenia | Znaczenie |
| --- | --- |
| `verified_ai_activity` | Poprawne poświadczenie skonfigurowanego producenta AI, związane z jego komponentem. |
| `ai_like_activity` | Wskazówki behawioralne do sprawdzenia; brak wystarczającego poświadczenia AI. |
| `automation` | Zaobserwowany wzorzec automatyzacji bez wymaganej podstawy do potwierdzenia AI. |
| `insufficient_evidence` | Zebrane dane nie pozwalają na wskazane rozstrzygnięcie. |

Koszt modelu pochodzi z rzeczywistych pól `usage` serwera. Brak pomiaru pozostaje brakiem pomiaru. Rejestr liczy także próby zakończone niepowodzeniem. Tokeny i czas wywołania nie są pełnym kosztem GPU, energii, przechowywania czy pracy operatora.

## Obsługa i dokumentacja

- [Wdrożenie, uruchamianie, kopie i diagnostyka](docs/OPERATIONS.md)
- [Integracja logów, producentów i SBOM](docs/INTEGRATION.md)
- [API operatora](docs/API.md)
- [Architektura i granice zaufania](docs/ARCHITECTURE.md)
- [Model zagrożeń](SECURITY.md)
- [Analityk i dodatkowe obserwacje](docs/ANALYST.md)
- [Predykcja, pomijanie i zachowanie dowodu](docs/PERCEPTION.md)
- [Load balancer i markery](docs/MARKERS.md)
- [Dowód strukturalny i warunek publikacji](docs/STRUCTURAL_ADVANTAGE.md)
- [Pochodzenie koncepcji i zakres wersji](docs/LINEAGE.md)

## Weryfikacja i odtworzenie

```text
python -B -m unittest discover -s tests -v
python -B -m validation.structural_proof --split development --output /outside-repository/development.json
python -B scripts/check_publication.py
```

Pełna próba natywna ma osobny, prywatny katalog i rzeczywiście wywołuje dwa lokalne modele. Tworzy wyłącznie własne backendy i pliki. Szczegóły protokołu, budżet wywołań i bramki znajdują się w [dokumencie dowodu](docs/STRUCTURAL_ADVANTAGE.md) oraz [instrukcji operatora](docs/OPERATIONS.md). Zwykłe CI uruchamia testy funkcjonalne i certyfikację rozwojową; nie podszywa się pod wykonanie lokalnego Bielika.

## Zakres wersji 0.1

To lokalne narzędzie obserwacji i wspomagania decyzji operatora. Nie wykonuje automatycznych blokad, poleceń powłoki ani działań zaproponowanych w logu. Granica instrumentacji, zaufanie do kluczy i kompletność pozyskanych danych wyznaczają granicę rozstrzygnięcia. Ogromny strumień wymaga rozdzielenia na okna i źródła oraz własnej polityki retencji; ta wersja nie obiecuje nieograniczonej skali ani zgodności dowolnego parsera z dowolnym formatem.

Licencja jest dostępna w [LICENSE](LICENSE). Publiczna dostępność kodu nie oznacza licencji open source. Zakres własnych prób i warunki wdrożeń innych podmiotów określa tekst licencji.

## Najnowszy wynik i granice

R20 kwalifikuje ograniczoną oszczędność kosztu planowania w syntetycznych rodzinach, nie wykrywanie ukrytej AI. R20F uzyskał 46,87% mniej CPU niż silny grupowany planista przy identycznych śladach i decyzjach. W osobnym teście Collector Contrib v0.167.0 oszczędność analizy planowania wyniosła 30,65%, ale całego przebiegu tylko 3,15% CPU i 2,97% czasu ściennego. Test był izolowany; wynik nie jest jeszcze kwalifikacją aplikacji ani przewagą całego systemu. Kryteria obserwowalności czytelnej dla człowieka są hipotezą badawczą i wymagają osobnego pomiaru. [Raport R20 i kierunek kontroli człowieka](https://github.com/DonkeyJJLove/writeups/blob/master/badania/predictive-observability/R20-wyniki-i-koncepcja-kontroli-czlowieka.md).
