# AI Observability Cyclometer

**Lokalny system obronnej obserwowalności procesów z AI.** Przyjmuje logi, wiąże zdarzenia z komponentami i śladami wykonania, analizuje powtarzalne relacje, a lokalnemu analitykowi AI pozwala dobrać brakujące obserwacje. Każda sprawa zachowuje dowody, granice rozstrzygnięcia i koszt rzeczywistych wywołań modelu.

Autor: **Sebastian Wieremiejczyk / DonkeyJJLove**. Python 3.11+, Windows i Linux, bez zewnętrznych zależności wykonawczych. Bielik działa przez lokalny interfejs zgodny z `/v1/chat/completions`. System obejmuje CLI, uwierzytelnione API, panel operatora, odczyt dopisywanych plików i lokalny load balancer z markerami.

## Cel obserwacji

Słabszy obliczeniowo analityk może dostać lepsze warunki obserwacji: identyfikatory rzeczywistych przejść, poświadczone pochodzenie zdarzeń, kontekst komponentów oraz możliwość odczytania brakującego fragmentu śladu. Jeżeli dwa wykonania pozostawiają identyczny zwykły log, nawet idealny analityk tego logu nie rozstrzygnie ich różnicy z pewnością. Dodatkowy kanał obserwacji może tę różnicę ujawnić.

Projekt realizuje ten mechanizm w działającej aplikacji. Jego przewaga jest **warunkowa i informacyjna**. Porównanie ze zwykłym logiem o zdefiniowanych polach, porównanie z kompletnym konwencjonalnym tracingiem oraz koszt pełnego i skróconego kontekstu są osobnymi ocenami. Pełny tracing z równoważnymi dowodami może dostarczyć tych samych odpowiedzi.

**Warunek wydania:** publikację dopuszcza dopiero komplet bramek z [PRODUCT_RELEASE_GATES.json](PRODUCT_RELEASE_GATES.json). Samo uruchomienie aplikacji, liczba testów ani dowód na skończonym modelu nie stanowią spełnienia wszystkich warunków wydania. Wyniki należy czytać wraz z zamrożonym protokołem, zakresem danych i rejestrem niepowodzeń. [Opis dowodu](docs/STRUCTURAL_ADVANTAGE.md) wyjaśnia dokładnie, co można rozstrzygnąć.

Materiały dopuszczonego wydania znajdują się w [validation/evidence](validation/evidence/): wynik natywny, zamrożenie źródeł, certyfikat strukturalny i jawne ograniczenia. Brak takiego materiału lub bramka inna niż PASS oznacza, że danej wersji nie wolno przedstawiać jako dopuszczonego wydania.

## Stan wydania i dokumentacja

**Aktualna wersja kodu: 0.1.2.** [PR #1](https://github.com/DonkeyJJLove/ai-observability-cyclometer/pull/1) został scalony do `main`. [Weryfikacja po scaleniu](validation/evidence/maintenance-0.1.2/README.md) potwierdza 4/4 warianty końcowego CI i sprawdzoną instalację na MOON. [Stan po publikacji](validation/evidence/POST_PUBLICATION_STATUS.md) zachowuje historię wykrycia i naprawienia problemu na Windows.

Historyczne 17/17 bramek i 21,23% redukcji tokenów dotyczą zamrożenia wersji 0.1.1 przy commicie `b16acd67ff8fd13b455e5afb45b28d9acf9f9946`; nowa kwalifikacja modelowa ma status **NOT_RUN**. [Pełny opis mechanizmów z diagramami](validation/evidence/Mechanizmy_obserwacji_i_powstawanie_przewagi.md) wyjaśnia powstawanie przewagi.

## Nowe badanie: przewaga operacyjna i adaptacja

[Metaprompt wykonawczy](docs/METAPROMPT_BADAN_ADAPTACYJNYCH.md), [model pojedynku operacyjnego](docs/OPERACYJNY_POJEDYNEK.md) i [metody ewolucji metastruktury](docs/EWOLUCJA_METASTRUKTURY.md) wyznaczają następny etap. Pytanie dotyczy całej drogi od obserwacji do poprawnej reakcji przed skutkiem, z osobnym pomiarem wkładu informacji, cyklometru i adaptacji.

[Laboratorium inżynierskie](labs/adaptive_observability/README.md) obejmuje kontrolowany proces, rzeczywisty transport HTTP, kontenery, niezależną ocenę skutków oraz próby obecnej percepcji. **Nie jest jeszcze wykonaniem pełnego pojedynku modeli ani dowodem trwałej adaptacji.** Reguły blokowania w tym laboratorium należą do stanowiska testowego; nie włączają automatycznej prewencji do aplikacji 0.1.2. [Raport](validation/evidence/adaptive-lab/README.md) rozdziela wyniki wykonane od zaprojektowanych.

[Kolejny etap implementacji](docs/PAMIEC_I_TERMIN_REAKCJI.md) dodaje trwałą pamięć motywów, samowystarczalne kodowanie struktur i wartości, checkpointy 0/8/32/128 oraz rzeczywisty wyścig reakcji z terminem wykonania syntetycznej operacji. Niezależny weryfikator odtwarza dane i prognozy z zapisanych śladów. Kod rozdziela poprawę prognozowania od oszczędności kosztu i od terminowej ochrony; samo istnienie pamięci nie spełnia bramki przewagi operacyjnej.

## Praktyczne zastosowania

**Nadzór nad własnymi agentami AI.** Zarejestruj producenta logów związanego z konkretnym komponentem agenta. Podpisane zdarzenia jego rzeczywistych wywołań łączą się z obserwacjami lokalnego proxy. Operator otrzymuje potwierdzone pochodzenie zarejestrowanego producenta, listę śladów i powiązane wyniki. Sam napis „AI” w logu nigdy nie wystarcza do potwierdzenia pochodzenia.

**Odtwarzanie rozproszonego przebiegu działania.** Ten sam agent może korzystać z kilku komponentów i backendów. Markery load balancera wiążą przyjęty ruch z wybraną trasą; `trace_id`, `parent_id` i sesja pozwalają zestawić decyzję, wykonanie oraz odpowiedź. Brak rodzica, niespójny marker albo zmiana deklarowanego komponentu zostają wskazane wraz z identyfikatorami dowodów.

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
