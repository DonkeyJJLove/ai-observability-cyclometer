# Architektura i znaczenie obserwacji

Produkt łączy dwie pętle. Pętla deterministyczna przetwarza każdy przyjęty rekord w zakresie sprawy, sprawdza jego pochodzenie i bada relacje. Pętla modelu otrzymuje ograniczony kontekst, wskazuje potrzebny odczyt i proponuje ocenę z cytowaniami. Wynik modelu nie daje sam sobie uprawnienia do działania ani do nadania pochodzenia AI.

```mermaid
flowchart TD
  S["Logi i obserwacje proxy"] --> N["Normalizacja i trwały zapis"]
  N --> V["Pochodzenie, relacje, SBOM"]
  V --> P["Predykcja i dokładna kontrola nowości"]
  P --> L["Lokalny analityk AI"]
  L --> C["Weryfikacja propozycji odczytu"]
  C --> N
  L --> R["Weryfikacja oceny i cytowań"]
  V --> R
  R --> E["Sprawa i pokwitowanie w metałańcuchu"]
```

## Magazyn i metałańcuch

`Store` utrzymuje SQLite WAL i sekwencyjny łańcuch HMAC zdarzeń. Tożsamość, czas, semantyczne pola, poprzedni skrót oraz źródło wewnętrznego zapisu są związane z wpisem. Przyjęty rekord ma identyfikator sekwencji i skrót. Samo dostarczenie z zewnątrz pola `_origin`, nazwy źródła lub obiektu podobnego do pokwitowania nie daje prawa do zapisu wewnętrznego artefaktu.

Import SBOM i zapis sprawy są transakcjami związanymi z wewnętrznym pokwitowaniem pełnej treści. Zwykła zmiana tabeli artefaktu, nawet wraz z przeliczeniem niekluczowanego skrótu, nie zmienia wcześniejszego poświadczenia. Checkpoint wiąże identyfikator magazynu i koniec historii. Zewnętrznie zachowany checkpoint jest potrzebny do rozpoznania usunięcia końca.

To metałańcuch dowodowy i deklarowany graf komponentów, nie blockchain, rozproszony konsensus ani niezależna publiczna notaryzacja. Posiadacz klucza HMAC może tworzyć wiarygodne dla tego klucza wpisy. Ochrona kluczy i procesu obserwacji jest założeniem systemu.

## Cyklometr

`cyclometer.py` tworzy krótkie uporządkowane wzorce ról komponentów, typów zdarzeń i działań w obrębie znanych śladów/sesji. Nazwy komponentów są zastępowane lokalnymi rolami tylko przy porównaniu wzorca; dowody nadal zachowują rzeczywiste identyfikatory. Powrót do komponentu, powtarzający się motyw i cykl wskazań rodziców to odrębne ustalenia.

Cykl w sekwencji zdarzeń nie jest automatycznie fizyczną pętlą sprzężenia zwrotnego. Zadeklarowany rodzic nie dowodzi rzeczywistej przyczyny. Powtarzalny motyw nie rozstrzyga, czy działa człowiek, skrypt lub model. Brak danych, ucięte wyjścia cech i niezgodne zegary są ujawniane. To precyzyjne, ograniczone operacjonalizowanie semantycznej analizy relacji.

## Obserwacja aktywna przez markery

Proxy wybiera jawnie dozwolony lokalny backend i wytwarza uwierzytelniony znacznik wraz z trace ID. Niezaufany klient nie dostarcza własnego poświadczonego znacznika na tej granicy. W magazynie ląduje obserwacja rzeczywiście wybranej trasy, odpowiedzi lub błędu; nie sam zamiar routingu modelu.

Jednak ruch sam w sobie nie identyfikuje modelu. Agent, który ma być rozpoznany jako skonfigurowany AI, emituje osobne poświadczenie swojego rzeczywistego działania. Oba kanały można korelować po śladzie. Współdzielony klucz producenta wiąże zarejestrowany komponent, nie cały komputer ani dowolną sesję o podobnej nazwie.

## Predykcja i dobór dodatkowej obserwacji

Predyktor przewiduje kolejne ramki relacji na podstawie dotychczasowej sekwencji, zanim zaktualizuje się bieżącym rekordem. O pominięciu decyduje następnie dokładne porównanie pól i stanu weryfikacji. To pomijanie powtarzalnego szczegółu w kontekście modelu; przyjęty materiał pozostaje w magazynie, a detektor deterministyczny widzi pełny zakres.

Certyfikat wiąże uporządkowany zbiór źródłowy, pozostałości niezbędne do odtworzenia i wynik deterministyczny. Zachowanie rekonstrukcji oznacza zachowanie zadeklarowanej rodziny deterministycznych zapytań. Nie daje twierdzenia o identycznych odpowiedziach LLM ani o wszystkich przyszłych zadaniach. Różnorodny strumień może nie dawać żadnej oszczędności.

Dobór obserwacji przez model jest odczytem zamrożonego magazynu. Nie steruje backendami i nie otwiera dodatkowych plików. Propozycja musi wskazywać znany dowód, dozwolony katalog, kierunek oraz limit. Zaakceptowany odczyt nadal mieści się w filtrze i budżecie pierwotnej sprawy. Wszystkie próby trafiają do pokwitowania, w tym odrzucone propozycje.

## Elementy produktu

| Element | Pliki | Odpowiedzialność |
| --- | --- | --- |
| Wejścia | `adapters.py`, `events.py` | Ograniczony parsing, redakcja typowych sekretów, kursor i normalizacja. |
| Dowody | `store.py`, `provenance.py` | Zapis, pochodzenie producentów, integralność artefaktów i checkpointy. |
| Relacje i kontekst | `cyclometer.py`, `perception.py` | Cechy, niespójności, dokładna kontrola predykcyjnego pomijania. |
| Model | `llm.py`, `analyst.py` | Lokalny transport, katalog odczytów, walidacja oceny i pomiary. |
| Obserwator routingu | `markers.py`, `proxy.py` | Poświadczone metadane rzeczywistego przejścia przez proxy. |
| Eksploatacja | `runtime.py`, `api.py`, `cli.py`, `static/` | Budżet, blokady, API, panel i polecenia operatora. |

Repozytorium zawiera oddzielny walidator skończonego modelu obserwowalności i harness natywnego produktu. Oba są jawne i powtarzalne, lecz tylko uruchomienie natywne z pokwitowaniami potwierdza rzeczywisty udział lokalnych modeli.
