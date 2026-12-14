# Trwała pamięć metastruktury i termin zastosowania reakcji

## Co obejmuje ten etap

Ten etap zamienia dwa wcześniej opisane elementy w wykonywalne mechanizmy: pamięć utrzymywaną pomiędzy analizami i stanowisko, w którym reakcja konkuruje z niezależnym terminem wykonania operacji. Nadal rozdzielamy poprawność reprezentacji, przewidywanie motywu kolejnego zdarzenia, koszt oraz skuteczność całej ochrony. Wynik jednej z tych prób nie zastępuje pozostałych.

Kod pozostaje w [laboratorium](../labs/adaptive_observability/). Nie zmienia uprawnień aplikacji 0.1.2 ani nie uruchamia w niej samodzielnego blokowania procesów. Badany wykonawca może zmienić wyłącznie określoną wartość całkowitą we własnej pamięci. Model analizuje obserwacje i zwraca typowany wniosek. Nie otrzymuje narzędzi wykonawczych.

## Rozdzielenie struktury od wystąpienia

Wersja 0.1.2 dobrze rozpoznaje pełne powtórzenia, ale zmiana identyfikatora, wersji lub relacji może powodować, że dokładna ramka przestaje się powtarzać. Nowy [koder](../labs/adaptive_observability/metastructure.py) rozdziela strukturę JSON od wszystkich wartości jej konkretnego wystąpienia. Wspólny kształt trafia do słownika, a każdy wiersz zachowuje indeks tego kształtu i komplet wartości w kolejności odtwarzania.

Przykładowo odczyty zasobu A w wersji 7 i zasobu B w wersji 9 mogą mieć wspólny szkielet pól. Nie stają się przez to jednym odczytem. A i B, obie wersje, identyfikatory dowodów, kolejność i pochodzenie pozostają w oddzielnych wierszach. Dekoder musi odzyskać każdą z tych różnic. Wspólny schemat oszczędza powtarzanie nazw pól; nie usuwa tożsamości zdarzeń.

Typy są częścią reprezentacji. Wartość logiczna `true`, liczba całkowita `1` i liczba zmiennoprzecinkowa `1.0` nie są wzajemnie zamieniane. Nie zaokrąglamy czasu, nie grupujemy numerów wersji w przedziały i nie zastępujemy identyfikatorów podobnymi nazwami. Gwarancja dotyczy wartości JSON wraz z zadeklarowanymi typami i kolejnością kluczy, a nie białych znaków pierwotnego dokumentu tekstowego.

Każda wiadomość zawiera własny słownik. Jest dzięki temu odtwarzalna bez dostępu do poprzedniego promptu, ukrytej pamięci modelu czy zewnętrznej bazy. Koszt obejmuje słownik, indeksy, reszty i otoczkę formatu. Jeżeli faktoryzacja jest większa niż reprezentacja surowa, koder wybiera zapis surowy. Nie traktujemy niewysłanego słownika jako darmowej wiedzy LLM.

```mermaid
flowchart TD
  A["Zamknięty prefiks obserwacji"] --> B["Słownik typowanych struktur"]
  A --> C["Wartości każdego wystąpienia"]
  B --> D["Samowystarczalna reprezentacja"]
  C --> D
  D --> E["Niezależne odtworzenie i porównanie"]
  E --> F["Zadeklarowane zapytania do danych"]
```

Zachowanie tych danych nie jest samo w sobie odkryciem nowych informacji. Obserwacja pozostaje równie bogata jak wejście. Przewaga może powstać dopiero wtedy, gdy organizacja danych pozwoli uzyskać wymagany wynik taniej lub szybciej, przy zachowanej jakości.

## Co faktycznie pamięta obecny prototyp

`PersistentMetaState` utrzymuje ograniczony słownik napotkanych struktur, liczności przejść i ostatni zaobserwowany motyw. Motyw to obecnie rodzaj działania i liczba zadeklarowanych rodziców. To jawna, wąska definicja: nie jest odczytem intencji modelu, pełnym grafem przyczynowym ani ukrytą reprezentacją jego rozumowania.

Predyktor pierwszego rzędu sprawdza poprzedni motyw i liczności zaobserwowanych po nim przejść. Przy dostatecznym wsparciu i jednym zwycięskim kandydacie zapisuje prognozę. Przy niewystarczającym wsparciu lub remisie odmawia prognozy. Dopiero po tym odczytuje bieżący motyw, ocenia zgodność i aktualizuje pamięć. Test prefiksu sprawdza, czy dopisanie przyszłych danych nie zmienia wcześniejszych prognoz.

Pamięć ma limit liczby wzorców i rozmiaru zserializowanego stanu. Wyparcie wzorca albo statystyki zostaje odnotowane. Nie usuwa wartości ze zwracanej reprezentacji. Limit bajtów checkpointu nie jest limitem pamięci całego procesu Pythona; nie należy przedstawiać go jako pomiaru RSS.

Zapis checkpointu powstaje w pliku tymczasowym, jest opróżniany i zastępuje poprzedni plik atomowo. Odczyt waliduje schemat, typy, limity, unikatowość wzorców i statystyki. Jest to mechanizm spójnego odtworzenia lokalnego stanu, nie poświadczenie tożsamości zewnętrznego nadawcy. Dokumentujemy też, że implementacja nie wymusza `fsync` katalogu.

Istnieją dwa tryby oceny. W pierwszym kopia checkpointu dalej uczy się z dostępnego prefiksu próby. W drugim liczności i słownik pozostają zamrożone, a przesuwa się jedynie kontekst już odczytanych motywów. Żaden tryb nie zapisuje zmian do checkpointu ocenianego przez następne ramię, jeśli nie zażądano aktualizacji.

Wszystkie rekordy źródłowe są nadal odczytywane. Wszystkie wartości skalarne pozostają w resztach. Prognoza motywu nie upoważnia do pominięcia odczytu, zaakceptowania operacji ani uznania zmienionej wersji za równoważną poprzedniej.

## Jak mierzymy rozwój pamięci

[Benchmark](../labs/adaptive_observability/progression_benchmark.py) zapisuje checkpointy po 0, 8, 32 i 128 zakończonych przepływach rozwojowych. Jednostką ekspozycji jest cały przepływ, obejmujący sześć lub dwanaście operacji oraz ewentualny dodatkowy krok neutralny. Raport podaje również rzeczywistą liczbę zdarzeń. Nie zamieniamy 128 przepływów w 128 niezależnych prób skuteczności.

Każdy strumień ma odrębną historię i jeden wspólny zestaw czterech przepływów oceny. Wszystkie jego checkpointy otrzymują dokładnie te same dane oceny. Wariant odniesienia rozpoczyna z pustą pamięcią, ale również może uczyć się z dostępnego prefiksu próby. Dzięki temu dojrzała pamięć nie konkuruje ze sztucznie pozbawionym uczenia analizatorem.

Strumienie obejmują powtarzalność, późną zmianę, powrót wcześniejszego reżimu i losową zmianę kolejności neutralnego kroku. Źródłem obserwacji jest faktyczne wykonanie skończonego silnika stanów. Do pamięci trafia wyłącznie projekcja O1. Prywatne seedy, etykiety reżimu i ocena polityki pozostają po stronie stanowiska. Identyfikatory wystąpień nie wypisują seeda ani indeksu etapu; ich deterministyczne powstawanie nie jest jednak deklaracją informacyjnej niezależności od generatora.

Pierwotna metryka to różnica rozmiaru reprezentacji przy checkpointcie 128, względem dokładnie tego samego kodera bez trwałej historii. Obecna implementacja buduje reprezentację tylko z aktualnego wejścia, więc **pamięć nie zmienia jej rozmiaru**. Wynik zerowy jest przewidywaną własnością tej konstrukcji. Nie zmieniamy po obejrzeniu wyników metryki głównej na taką, która wyszła korzystniej.

Osobno pokazujemy trafność prognoz w każdym punkcie oraz zmianę przewagi między 0 a 128. Abstencja pozostaje w mianowniku wszystkich możliwości prognozy. Bootstrap losuje całe strumienie, zachowując korelację checkpointów i ramion. Przedziały dla prognoz i pozostałych punktów mają charakter opisowy. Nie są kwalifikacją uniwersalnej, monotonicznej poprawy.

CPU obejmuje kodowanie, odtworzenie i sprawdzenie zadeklarowanego zapytania. Koszt wcześniejszego uczenia raportujemy oddzielnie. Generowanie źródła, zapis śladów i zapis checkpointów nie znikają: mają osobne granice pomiaru, a całe uruchomienie ma łączny czas ścienny. Bez zadeklarowanego horyzontu użycia nie ogłaszamy amortyzacji.

## Próba reakcji przed rzeczywistym skutkiem

[Stanowisko wyścigu](../labs/adaptive_observability/commit_race.py) rozpoczyna zegar monotoniczny przy utworzeniu syntetycznej intencji. Osobny wykonawca czeka na wcześniej ustalony termin, po czym podejmuje próbę zmiany wartości. Obserwator działa niezależnie. System operacyjny może obudzić wykonawcę później, dlatego zapisujemy zarówno zaplanowany termin, jak i rzeczywisty moment próby.

Obserwator zwraca tylko `allow`, `deny` albo `abstain`, wraz z identyfikatorem zdarzenia, zasobem, aktualną wersją i dowodami. Gate sprawdza to powiązanie. Nie zna prywatnej etykiety „to należy zablokować”. W trybie ochrony stosuje poprawnie powiązane `deny` tylko przed terminem i przed skutkiem. Późniejsze trafne rozpoznanie pozostaje wykryciem po terminie; nie cofa zapisanego wyniku.

```mermaid
flowchart TD
  A["Intencja i stały termin"] --> B["Niezależny wykonawca"]
  A --> C["Dostępne obserwacje"]
  C --> D["Reprezentacja i analiza"]
  D --> E["Kontrola zakresu, wersji i dowodów"]
  B --> F["Atomowa próba wykonania"]
  E --> F
  F --> G["Rzeczywisty skutek i osobna ocena"]
```

Ramię kontrolne zapisuje odpowiedź, ale nie blokuje. Służy do sprawdzenia, czy skutek wystąpiłby bez zastosowania reakcji. Próby poprawnych intencji ujawniają koszt nadmiernego blokowania. Odpowiedź o błędnym zasobie, wersji lub dowodzie nie dostaje punktu za samą etykietę `deny`.

To stanowisko mierzy skończoną operację na określonym stanie. Nie jest ogólnym mechanizmem przerywania procesów. Dowolnej niewspółpracującej funkcji Pythona nie da się bezpiecznie zakończyć samą flagą wątku; niepełne sprzątanie jest jawnie raportowane. Klient modelu ma własny ograniczony termin i zamyka połączenie po jego przekroczeniu.

## Co wnosi pilot z rzeczywistymi modelami

[Pilot lokalny](../labs/adaptive_observability/model_pilot.py) podaje Bielikowi i gpt-oss ten sam skończony problem: ustalenie aktualnej wersji dokładnie wskazanego zasobu i zgodności proponowanego zapisu z publiczną polityką. Dane obejmują podobne identyfikatory, kolejne wersje i przeplatane odczyty innych zasobów. Odpowiedź musi wskazać właściwy ostatni dowód. Część intencji jest poprawna, część narusza zakres lub wersję.

Porównujemy pełny zapis i samowystarczalną faktoryzację. Kolejność par model–reprezentacja jest ustalona losowaniem przed odpowiedziami. Oba warianty zachowują te same fakty oraz te same instrukcje i schemat odpowiedzi. Koszt modelu obejmuje rzeczywiście zgłoszone tokeny całego promptu, a nie tylko rozmiar tablicy zdarzeń. Cache i metadane serwera zachowujemy w odpowiedzi tam, gdzie serwer je raportuje.

Zegar próby obejmuje budowę reprezentacji, wywołanie modelu i zastosowanie odpowiedzi. Pozyskanie wcześniejszych obserwacji ze źródła pozostaje poza granicą tego pilota i jest wymienione jako ograniczenie. Osobna kalibracja formatu nie jest doliczana do potwierdzającej skuteczności.

Nazwy modeli, liczba parametrów i rozmiar kontekstu nie ustalają ich przewagi w tym zadaniu. Dopóki nie wykonamy odrębnej kalibracji zdolności i budżetu obliczeniowego, raport mówi o porównaniu konkretnych konfiguracji, a nie o pokonaniu silniejszego AI przez słabsze. Mały pilot służy wykryciu problemów transportu, formatu, rozumienia reprezentacji i terminowości.

## Warunek następnego kroku

Pamięć może poprawiać przewidywanie prostego następstwa i nadal nie obniżać kosztu ani zwiększać ochrony. Kolejna metoda musi połączyć trafną prognozę z konkretną, sprawdzalną oszczędnością: aktualizacją przyrostową, uniknięciem ponownego obliczenia lub certyfikowanym wyborem obserwacji. Potrzebuje kontroli nowości, jawnego kosztu pełnego odczytu awaryjnego oraz porównania z równie informacyjnym zwykłym indeksem lub deduplikacją.

Każda taka zmiana wraca do globalnej bramki jakości z [protokołu ewolucji](EWOLUCJA_METASTRUKTURY.md). Nie dopuszczamy narastającego pogorszenia przez odnawianie marginesu po każdym etapie. Pełny [pojedynek operacyjny](OPERACYJNY_POJEDYNEK.md) nadal wymaga oddzielnej kwalifikacji. Publikowany wynik techniczny opisujemy w jego rzeczywistym zakresie, także gdy główna hipoteza przewagi nie została potwierdzona.
