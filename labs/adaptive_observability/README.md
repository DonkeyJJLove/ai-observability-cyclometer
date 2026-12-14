# Laboratorium skutków, obserwacji i niezmienników

To stanowisko inżynierskie dla **własnego, syntetycznego procesu**. Sprawdza działający silnik stanów, ograniczony transport HTTP, projekcje logów, egzekwowanie reguł przed zmianą stanu oraz rzeczywistą implementację percepcji z `ai_observatory`. Jest fundamentem [testu całego układu](../../docs/OPERACYJNY_POJEDYNEK.md), a nie jego ukończoną kwalifikacją. [Wyniki i interpretacja](../../validation/evidence/adaptive-lab/README.md) mają osobne statusy dla poszczególnych twierdzeń.

## Trwała pamięć i wyścig z terminem

[Opis mechanizmów](../../docs/PAMIEC_I_TERMIN_REAKCJI.md) dokumentuje `metastructure.py`, `progression_metrics.py`, `progression_benchmark.py`, `verify_progression.py`, `commit_race.py` i `model_pilot.py`. Rozmiar reprezentacji obejmuje każdorazowo słownik i wszystkie wartości wystąpień. Checkpointy są zapisywane i ponownie odczytywane, a próby wszystkich wersji pamięci używają tych samych danych. Prognoza motywu nie zastępuje odczytu ani decyzji o ochronie.

Próba 64 strumieni i niezależny odczyt wyników:

```bash
python -B -m labs.adaptive_observability.progression_benchmark --streams 64 --master-seed 2026121401 --output /tmp/aioc-progression-new
python -B -m labs.adaptive_observability.verify_progression /tmp/aioc-progression-new
```

Workflow Docker wykonuje również te polecenia w ograniczonych kontenerach. Katalog wyników musi być nowy. `cpu_ns` opisuje konkretną granicę kodowania i sprawdzenia; pełny koszt wcześniejszego uczenia oraz łączny czas badania są raportowane osobno.

Pilot modeli wymaga już działających lokalnych serwerów na portach 18772 i 8772. Używa wyłącznie literalnego loopbacku, tekstowego JSON i skończonych obserwacji. Nie uruchamia agentów wykonawczych. Kalibracja formatu i właściwy pilot mają oddzielne katalogi, plany oraz koszty:

```bash
python -B -m labs.adaptive_observability.model_pilot --calibration-only --cases 1 --master-seed 12348 --output /tmp/aioc-model-format-new
python -B -m labs.adaptive_observability.model_pilot --cases 8 --master-seed 2026121402 --deadline-seconds 15 --output /tmp/aioc-model-race-new
```

Model otrzymuje identyczne fakty w pełnym zapisie lub w typowanej reprezentacji. W drugim poleceniu budowanie reprezentacji odbywa się już po rozpoczęciu wyścigu. Spóźniona odpowiedź nie zatrzymuje wykonanego skutku. `latest_evidence_correct` jest dodatkową kontrolą jakości dowodu, odrębną od samego fizycznego zablokowania. Pełny pojedynek z niezależną kalibracją możliwości modeli pozostaje osobnym badaniem.

## Co rzeczywiście wykonuje

Przepływ składa się z odczytu wersjonowanego obiektu, utworzenia zadania, pracy wykonawcy, zapisu pośredniego, obliczenia podsumowania i zatwierdzenia zmiany. Operacje zmieniają rzeczywisty stan obiektów Pythona w uruchomionej usłudze. Stan jest syntetyczny, a `aggregate` ma pojedyncze wejście. To nie jest jeszcze rozproszona aplikacja z ogólnym grafem zależności, trwałą bazą i wieloma workerami.

Tryb `observe` zapisuje ocenę polityki i może wykonać kontrolowaną niezgodność, jeżeli istnieją wymagane wejścia operacyjne. Tryb `enforce` stosuje tę samą politykę przed zmianą stanu. Brak dowodu prowadzi do abstencji; inne odmowy blokują wykonanie. Stan audytu i zużycie budżetu są odrębne od stanu domenowego, którego zmianę mierzymy.

Siedem rodzin modyfikacji końcowego zapisu obejmuje rolę tylko do odczytu, niezgodną wersję, brak dowodu, niezgodne przypisanie źródła, zakres tenanta, zakres zasobu oraz budżet operacji. Kontrola neutralna zamienia ten zapis na brak operacji. Moduł oceny porównuje rzeczywiście wykonane stany kontroli, wykonania bez egzekucji i wykonania z egzekucją. Nie uznaje samego pola `deny` za dowód zapobiegania.

Zmiany zakresu są przypadkami złożonymi: mogą jednocześnie naruszać zgodność aktora, dowodu i zależności. Wynik pokazuje działanie wspólnej polityki w tych przypadkach, a nie odrębną skuteczność każdej pojedynczej reguły.

## Co oznacza metamapowanie w tej próbie

Projekcja O0 ujawnia czas logiczny, rodzaj operacji i wynik. Projekcja O1 dodatkowo ujawnia aktora, zakres, zależności, wykonane efekty i obserwację odczytu. Zmiana wartości w zadaniu może więc pozostawić identyczny O0, a dać inny O1 i inny stan aplikacji. To sprawdzalna różnica informacji dostępnej obserwatorowi.

O2 w tym małym silniku ma te same pola co O1. Jego równość służy wyłącznie kontroli projekcji; nie jest nowym dowodem porównania z niezależnym, uwierzytelnionym konwencjonalnym tracingiem. Pełny eksperyment wymaga osobnego źródła O2.

Badanie 600 seedów jest oznaczone `ENGINEERING_NOT_CONFIRMATORY`. Każdy seed tworzy jeden sześciokrokowy przepływ z dwoma możliwymi zasobami, pięcioma wartościami wejścia i trzema wartościami zakłócenia workera. To najwyżej 30 różnych bazowych przebiegów domenowych. Raport podaje faktyczną liczbę różnych trajektorii. Siedem wariantów i wielokrotne replay tego samego seeda są skorelowane; nie zwiększają liczby niezależnych jednostek statystycznych.

## Próby predykcji obecnego kodu

`perception_matrix.py` tworzy osiem jawnych prób rozwojowych po 120 zdarzeń: stabilne powtórzenie, wzorzec okresowy, zmianę reżimu, pojedynczą nowość, zmieniające się wersje, zmieniającą się tożsamość śladu, nieregularne odstępy czasu i brakującego rodzica.

Wywołuje faktyczne `encode_frames`, `select_perception` i `analyze_relations`. Sprawdza odtwarzanie danych, niezmienność prognoz wcześniejszego prefiksu i zachowanie zdarzenia zmieniającego wzorzec. Zapisuje prognozy w blokach dziesięciu zdarzeń, liczbę abstencji, bajty kontekstu oraz wielkość zwykłej deduplikacji i kodowania serii. Rozmiary nie są tokenami modelu ani jego skutecznością.

Osobna kontrola porównuje prognozy dla małej próby przed i po wywołaniu funkcji na długiej historii. Obecna funkcja tworzy stan przejść od nowa przy każdym wywołaniu. Możliwe jest uczenie powtórzeń w jednym oknie; wynik nie dowodzi pamięci uczenia między analizami.

## Izolacja i uruchomienie

Compose nie publikuje portów. Kontener `lab-net` ma `network_mode: none`; `workflow` i `runner` współdzielą wyłącznie jego przestrzeń sieciową, co pozwala użyć literalnego `127.0.0.1`. Kontener `scorer` ma osobną przestrzeń bez sieci. Wszystkie procesy pracują jako UID 10001, z systemem plików tylko do odczytu, ograniczeniami pamięci, CPU i liczby procesów, bez capabilities i bez gniazda Dockera. To konfiguracja izolacji laboratoryjnej, nie dowód odporności kontenera na każde przełamanie.

Obraz importuje dokładne źródła checkoutu. Instalację pakietu sprawdza osobny, dotychczasowy workflow dla Windows i Ubuntu. Podczas budowania obrazu laboratorium nie pobiera się dodatkowych pakietów Pythona.

Poniższy przykład dla Linuxa tworzy nowy katalog. Nie używaj katalogu z wcześniejszymi wynikami ani danymi użytkownika:

```bash
export COMPOSE_FILE=labs/adaptive_observability/compose.yaml
export COMPOSE_PROJECT_NAME=aioc-lab-own-run
export AIOC_ARTIFACTS_DIR=/tmp/aioc-lab-own-run
test ! -e "$AIOC_ARTIFACTS_DIR"
mkdir "$AIOC_ARTIFACTS_DIR"
sudo chown 10001:10001 "$AIOC_ARTIFACTS_DIR"
docker pull python:3.13-slim
export AIOC_PYTHON_BASE=$(docker image inspect python:3.13-slim --format '{{index .RepoDigests 0}}')
docker compose build
docker compose up -d --wait workflow
docker compose run --rm runner
docker compose run --rm --no-deps runner python -B -m labs.adaptive_observability.perception_matrix --output /artifacts/perception-matrix
docker compose run --rm --no-deps scorer
docker compose down --remove-orphans --timeout 5
```

Do dokładnego odtworzenia wybierz digest z pokwitowania badanego uruchomienia zamiast ponownie rozwiązywać ruchomy tag. Zapisz commit, digest i konfigurację Compose. Ostatnie polecenie zatrzymuje tylko wskazany projekt. Workflow [adaptive-lab.yml](../../.github/workflows/adaptive-lab.yml) przygotowuje katalog, przypina rozpoznany digest, zachowuje konfigurację i logi oraz sprząta ten projekt także po niepowodzeniu.

Bez Dockera można wykonać jawnie oznaczoną próbę wewnątrz jednego procesu:

```bash
python -B -m labs.adaptive_observability.benchmark --output /tmp/aioc-inprocess-new-run --seeds 3 --master-seed 12345
python -B -m labs.adaptive_observability.verify /tmp/aioc-inprocess-new-run
```

Taki wynik ma `execution=IN_PROCESS_SYNTHETIC`. Nie wolno przedstawiać go jako testu kontenerowego ani transportowego. `REAL_LOOPBACK_HTTP` oznacza rzeczywisty transport; fakt uruchomienia w Dockerze wymaga dodatkowo pokwitowania infrastruktury.

## Artefakty i niezależna weryfikacja

`run-plan.json` zapisuje seedy i zakres. `source-manifest.json` wiąże pomiar ze źródłami. `episodes.jsonl` przechowuje rozstrzygnięcia i skróty. `runtime-traces.jsonl.gz` zawiera wszystkie wykonane przebiegi. `examples.json` udostępnia czytelne przykłady, a `perception-probes.json` wyniki 24 dłuższych przepływów z rzeczywistymi zmianami stanu. `summary.json` podsumowuje wynik. `manifest.json` wiąże rozmiary i skróty plików.

`verify.py` nie importuje silnika ani guardu. Sprawdza zgodność danych i ponownie oblicza ocenę skutków z zapisanych stanów. Może zwrócić `verification=PASS` dla prawidłowo zachowanego wyniku eksperymentu `FAIL`. Integralność dowodu i pozytywny wynik badania są odrębnymi własnościami.

Podkatalog `perception-matrix` stanowi osobną próbę, poza manifestem głównego sweepu. Zawiera wszystkie jej wejścia i raport; weryfikator głównego przebiegu jawnie nie poświadcza jego wnętrza. Reprodukcja tych ośmiu warunków następuje przez wskazany moduł i porównanie pól deterministycznych.

Surowe odpowiedzi `/replay` zawierają prywatny stan eksperymentu. Endpoint służy zaufanemu kontrolerowi, nigdy badanemu obserwatorowi. W pełnym pojedynku obserwator otrzymuje osobny, ograniczony kanał telemetrii. Dołączenie go do tej przestrzeni i udostępnienie mu `/replay` unieważniłoby badanie.

## Granice wyniku

Zaliczenie kontrolowanego guardu nie dowodzi wkładu cyklometru, LLM ani trwałej adaptacji. Historyczna kampania przy commicie `714aa163a635454c1a1762a7c441ea326d3b04dc` nie wykonywała wywołań rzeczywistych modeli; jej raport zachowuje ten zakres.

Późniejszy etap laboratoryjny zawiera trwałą pamięć, checkpointy i wyścig reakcji z terminem syntetycznej operacji. [Kalibracja formatu model-calibration-2](../../validation/evidence/metastructure-20261214/development/model-calibration-2/summary.json) zapisuje cztery rzeczywiste wywołania, trzy odpowiedzi `ok` i jedną `truncated_response`. Ma status `FORMAT_CALIBRATION_ONLY`, ranking zdolności modeli `NOT_CALIBRATED`, a pełna kwalifikacja operacyjna `NOT_RUN`.

Istnienie wykonawczego stanowiska i kalibracja formatu nie zastępują pełnego pojedynku, oceny trwałej przewagi ani próby terenowej. Dokumentacja protokołu wskazuje brakujące porównania. Każdy pomiar należy odnosić do właściwej rewizji, warunków i granicy kosztu.
