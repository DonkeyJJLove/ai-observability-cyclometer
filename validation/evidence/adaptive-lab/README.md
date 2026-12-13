# Wyniki laboratorium i projekt przewagi operacyjnej

**Wykonana część inżynierska: PASS. Pełny pojedynek modeli i trwała adaptacja: NOT_RUN.** Zbadano obecny kod percepcji oraz nowe, odizolowane stanowisko kontrolowania skutków. Nie zmieniono domyślnego działania aplikacji 0.1.2 ani historycznej kwalifikacji 0.1.1.

Źródła przebiegu: [commit 714aa16](https://github.com/DonkeyJJLove/ai-observability-cyclometer/commit/714aa163a635454c1a1762a7c441ea326d3b04dc). [Docker CI](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49176246871) oraz [CI Windows/Ubuntu](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49176246915) zakończyły się powodzeniem. [Pokwitowanie zbiorcze](ci-verification.json) podaje identyfikatory, źródła i zakres twierdzeń.

## Co wykonano

Kontenery zbudowano z obrazu wskazanego przez [niezmienny digest](docker-49176246871/base-image.txt). Sprawdzono rzeczywistą konfigurację przestrzeni sieciowej bez połączenia zewnętrznego, wspólnego loopbacku dla kontrolera i usługi, UID, braku portów hosta, systemu plików tylko do odczytu i ograniczeń uprawnień. [Pokwitowanie izolacji](docker-49176246871/isolation-verification.json) dotyczy tej konfiguracji, nie uniwersalnej odporności kontenera.

W kontenerze zaliczono **22 testy laboratorium**. Pełna aplikacja z dodatkowymi testami przeszła **130 testów na każdym z dwóch wariantów Ubuntu**; na każdym z dwóch wariantów Windows zaliczono **129 testów i jedno przewidziane pominięcie POSIX**, również 130 uruchomionych. Warianty obejmowały Python 3.11 i 3.13. Liczby te oznaczają sprawdzone własności kodu, nie liczbę niezależnych prób skuteczności AI.

Główne badanie wykonało **14 424 rzeczywiste żądania replay przez loopback HTTP** dla 600 seedów, a niezależny proces w osobnym kontenerze ponownie obliczył wynik z pełnych zapisów. Zaliczył wszystkie 600 instancji, zweryfikował wszystkie 14 424 przebiegi i odtworzył 24 dłuższe próby percepcji. [Podsumowanie](docker-49176246871/run/summary.json), [niezależna weryfikacja](docker-49176246871/offline-verification.txt) i [wyniki epizodów](docker-49176246871/run/episodes.jsonl) są jawne.

Zarejestrowany czas pętli sweepu wyniósł **64,13 s**; suma czasów wywołań replay, obejmujących wykonanie, transport i parsowanie, wyniosła **48,22 s**. To pomiar konkretnego stanowiska CPU i krótkich syntetycznych workflow. Nie jest opóźnieniem LLM, p99 reakcji obronnej ani wynikiem wyścigu do zatwierdzenia transakcji.

## Rozróżnialność i kontrola skutków

We wszystkich 600 parach zmiana wejścia procesu dała różny rzeczywisty skutek przy identycznej projekcji O0. Rozszerzone O1 odróżniało te wykonania. Pokazuje to warunkową korzyść dodatkowego kanału obserwacji: identyczne ubogie wejścia nie pozwalają jednoznacznie odróżnić tych dwóch światów, a dodatkowy pomiar dostarcza brakującej różnicy.

O2 w tej próbie jest aliasem O1. Zaliczenie jego zgodności nie stanowi odrębnego dowodu przewagi nad kompletnym konwencjonalnym tracingiem. Metastruktura wyliczona wyłącznie z O0 również nie odtworzy jednoznacznie różnicy, której O0 nie zawiera.

Siedem rodzin modyfikacji końcowego zapisu dało **4200 sparowanych kontroli**. W każdej kontrola bez egzekucji miała rzeczywisty efekt, a ograniczony guard zastosował odmowę przed zmianą stanu i usunął ten efekt względem kontroli neutralnej. **600 poprawnych przebiegów** zachowało identyczny stan z egzekucją i bez niej, bez niepotrzebnych blokad w tych przypadkach.

To wynik **nowego statycznego guardu stanowiska testowego**. Nie dowodzi udziału cyklometru ani modelu w blokowaniu, nie dodaje automatycznej prewencji do aplikacji i nie uzasadnia twierdzenia o skuteczności przeciw dowolnemu wrogiemu AI. Warianty zakresu są złożone i mogą naruszać kilka reguł jednocześnie.

### Rzeczywista szerokość próby

600 seedów obejmuje **30 odmiennych bazowych trajektorii domenowych**: dwa zasoby, pięć wartości wejścia i trzy wyniki workera. Siedem wariantów na seed to skorelowane kontrole, nie dodatkowe niezależne eksperymenty. Wszystkie 30 trajektorii wystąpiło w tej próbie; nie są to 30 rodzin rzeczywistych incydentów.

Podsumowanie zawiera opisową jednostronną granicę 95% dla częstości niepowodzenia całego seeda: około 0,498%, przy założeniu niezależnego losowania z tego konkretnego generatora. Nie wolno przedstawiać jej jako dolnej granicy skuteczności obrony AI w świecie rzeczywistym. Zakres generatora pozostaje znacznie węższy od zakresu przyszłego pojedynku.

## Wyniki obecnej percepcji

[Raport ośmiu warunków](docker-49176246871/run/perception-matrix/report.json) powstał w Dockerze z rzeczywistego kodu `ai_observatory.perception`. Każdy warunek ma 120 syntetycznych zdarzeń. [Pełne wejścia](docker-49176246871/run/perception-matrix/inputs.json) pozwalają odtworzyć wynik. Wszystkie warunki zachowały sprawdzane własności rekonstrukcji, a zmienione zdarzenia pozostały widoczne.

| Warunek | Pełny kontekst, bajty | Selekcja predykcyjna, bajty | Redukcja predykcyjna | Dokładna deduplikacja, bajty |
| --- | ---: | ---: | ---: | ---: |
| Stabilne powtórzenie | 38 969 | 9 471 | 75,70% | 8 679 |
| Wzorzec okresowy | 39 385 | 11 606 | 70,53% | 10 286 |
| Zmiana wzorca w połowie okna | 39 029 | 11 128 | 71,49% | 9 541 |
| Pojedyncze nowe zdarzenie | 38 978 | 10 536 | 72,97% | 9 216 |
| Zmieniająca się wersja | 40 539 | 40 539 | 0% | 40 539 |
| Osobny identyfikator śladu | 38 922 | 38 922 | 0% | 38 922 |
| Nieregularny odstęp czasu | 38 972 | 38 972 | 0% | 38 972 |
| Brakujący rodzic | 39 217 | 10 775 | 72,52% | 9 455 |

**Dokładna deduplikacja była mniejsza od reprezentacji predykcyjnej we wszystkich pięciu warunkach, w których wystąpiła kompresja.** Predyktor wymaga wcześniejszego wsparcia i zatrzymuje nieprzewidziane wystąpienia w pełnej postaci. Ta ostrożność ma koszt. Obecny pomiar rozmiaru nie dowodzi, że rekompensuje go lepszą trafnością modelu lub skutecznością ochrony; to wymaga osobnego porównania operacyjnego.

![Rozmiar kontekstu i prognozy w jednym oknie](perception-results.png)

W stabilnym oknie wykonano 114 prognoz i wszystkie pasowały do aktualnej ramki; sześć zdarzeń było abstencjami predyktora. Przy zmianie wzorca wykonano 110 prognoz, z których 109 pasowało. W bloku zawierającym zmianę było pięć trafnych prognoz na dziesięć zdarzeń, a następny blok miał dziesięć trafnych na dziesięć. To opis dopasowania dokładnych ramek, nie ocena rozumowania lub rozpoznawania szkodliwości przez model.

Kontrola międzywywołaniowa dała identyczne prognozy przed i po ekspozycji funkcji na długą historię. Potwierdza zgodną z kodem granicę: **predyktor uczy się w ramach pojedynczego wywołania, a nie zachowuje doświadczenie między analizami**.

W dodatkowych **24 przepływach po 96 zdarzeń**, obejmujących rzeczywiste zmiany wersji i skutków w silniku, pełny i wybrany kontekst miały łącznie po **1 783 889 bajtów**. Pominięto zero zdarzeń i wykonano zero prognoz. Zachowanie informacji zaliczono, lecz redukcja wyniosła 0%. To istotny kontrprzykład dla uogólniania oszczędności ze stabilnych powtórzeń na dynamiczny proces.

## Wniosek dla dalszego rozwoju

Potwierdzono sens konstruowania lepszych obserwacji i sprawdzalnej reprezentacji. Wykonane próby nie pokazują jeszcze, że włączenie cyklometru pozwala słabszemu modelowi wygrać operacyjnie. W nowej części badania liczba rzeczywistych wywołań LLM wynosi **0**. Historyczne wyniki Bielika nie są wynikiem tej kampanii.

Kolejnym przedmiotem rozwoju jest rozdzielenie wspólnego szkieletu procesu od zmiennych wystąpień, przy zachowaniu tożsamości, wersji i dowodów, a następnie trwała pamięć oraz dobór dodatkowych odczytów. Nowy mechanizm musi konkurować również z deduplikacją i deterministycznym guardem posiadającym te same informacje. Zmniejszenie rozmiaru kontekstu samo nie zalicza ochrony ani przewagi cyklometru.

[Model pojedynku](../../../docs/OPERACYJNY_POJEDYNEK.md) definiuje rzeczywisty termin commit, wspólną kohortę kontroli R0, dwanaście ramion oraz osobne kontrasty informacji, cyklometru, adaptacji i zdolności modelu. [Metoda ewolucji metastruktury](../../../docs/EWOLUCJA_METASTRUKTURY.md) określa sześć mechanizmów rozwoju, checkpointy 0/8/32/128 i przyjmowanie kandydatów na świeżych danych. [Metaprompt](../../../docs/METAPROMPT_BADAN_ADAPTACYJNYCH.md) łączy je w zadanie wykonawcze. Te dokumenty mają status projektu następnego doświadczenia.

## Odtworzenie wszystkich przebiegów

Pełny strumień runtime ma 8 386 051 bajtów po gzip. Zapisano go w dwóch częściach poniżej 5 MiB, aby zachować regułę wielkości plików repozytorium. Części są dokładnymi fragmentami oryginału, nie skróconymi danymi. [Manifest części](docker-49176246871/run/runtime-parts.json) podaje ich skróty i skrót oryginału. [Oryginalny manifest](docker-49176246871/run/manifest.json) pozostaje niezmieniony.

Z katalogu repozytorium, z Pythonem 3.11 lub nowszym:

```bash
python -B validation/evidence/adaptive-lab/materialize_run.py /tmp/aioc-reconstructed-new-run
python -B -m labs.adaptive_observability.verify /tmp/aioc-reconstructed-new-run
```

Pierwsze polecenie wymaga nowego katalogu, odtwarza oryginalny plik i sprawdza jego hash oraz wszystkie pliki oryginalnego manifestu. Drugie ponownie oblicza ocenę z pełnych danych. Podkatalog ośmiu prób percepcji jest jawnie poza zakresem głównego manifestu; jego wejścia i wynik zachowano osobno. Wykres odtwarza `plot_results.py`, wymagający matplotlib.

Artefakt CI ma identyfikator 16701483808 i hash ZIP `1479c70eb3af2c13bd5184960dc5254002e86ba9cb25033771dc889e069a808c`. Kopia w repo zachowuje istotne dane niezależnie od terminu retencji artefaktu Actions.

## Niepowodzenia i środowisko lokalne

Pierwsza konfiguracja workflow, [run 49175955564](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49175955564), została odrzucona przed uruchomieniem zadań. Kontekst `runner` przeniesiono z poziomu `env` zadania do kroku wykonania. Nie zmieniono algorytmu, scenariuszy ani progów na podstawie wyników końcowych; w tym nieudanym uruchomieniu eksperyment nie wystartował.

Próby rozwojowe obejmowały pierwszy sweep trzech seedów oraz próbę dwóch seedów do kontroli weryfikatora. Poprawiono nazwę raportowanego pola redukcji bajtów i jawnie rozdzielono integralność percepcji od pozytywnej kompresji. Nie były to dane zamrożonej kwalifikacji modeli.

Na MOON rozpoznano instalację ARTEX, lecz Docker Desktop w kontekście usługi nie uruchomił silnika. Alternatywny host odmówił dostępu do gniazda Docker. Zamiast zmieniać uprawnienia wykorzystano działający Docker w autoryzowanym CI. Nie utworzono zadania ARTEX i nie przypisano temu środowisku pomiarów wykonanych w GitHub Actions.
