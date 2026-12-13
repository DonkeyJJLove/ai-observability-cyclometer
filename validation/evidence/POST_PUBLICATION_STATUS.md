# Stan po publikacji

Kwalifikacja v2 wersji 0.1.1 zaliczyła 17/17 bramek, a łączny pomiar par wykazał 21,23% oszczędności tokenów wejściowych. Te wyniki pozostają związane z [oryginalnym commitem b16acd6](https://github.com/DonkeyJJLove/ai-observability-cyclometer/commit/b16acd67ff8fd13b455e5afb45b28d9acf9f9946). Dotyczą określonych warunków i zamrożenia, a nie braku wszystkich błędów ani automatycznej kwalifikacji późniejszych zmian.

## Dodatkowe CI i poprawka

[Pierwsze CI](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49165447092) zaliczyło oba warianty Ubuntu z Pythonem 3.11 i 3.13. Oba warianty Windows wykazały błąd odbioru odpowiedzi 503 przy przeciążeniu: 106 testów, 104 zaliczone, jeden błąd i jedno właściwe pominięcie POSIX. Wcześniejszy wynik natywny na MOON pozostaje zachowany.

[Poprawka w PR #1](https://github.com/DonkeyJJLove/ai-observability-cyclometer/pull/1) stosuje ograniczone etapowe zamknięcie połączenia, zachowuje ścisłe wymaganie 503 i limit równoległych żądań. Została scalona do `main` w [commicie de413e1](https://github.com/DonkeyJJLove/ai-observability-cyclometer/commit/de413e16ba6124ec61ba25154894e4d49d1bf970). [CI poprawki](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49166101688) zaliczyło 4/4 warianty: po 108 testów; na Windows w każdym wariancie 107 zaliczonych i jedno zamierzone pominięcie POSIX. Dane podsumowuje [POST_PUBLICATION_CI.json](POST_PUBLICATION_CI.json).

Wersja 0.1.2 jest poprawką utrzymaniową i zawiera zmieniony kod transportu. Nowa kwalifikacja modelowa ma status **NOT_RUN**; wynik 17/17 oraz pomiar tokenów v2 nie zostały przypisane do zmienionego kodu. Historyczna nazwa [PATCH_CANDIDATE.md](../../PATCH_CANDIDATE.md) pozostaje zachowana, lecz opis dotyczy już scalonej poprawki. Wskazany przebieg CI sprawdza poprawkę przed scaleniem. Końcową weryfikację opisuje następna sekcja.

## Weryfikacja 0.1.2 po scaleniu

[Commit 7da26e6](https://github.com/DonkeyJJLove/ai-observability-cyclometer/commit/7da26e6748d3ec26373978833d8dd06a0556874f) przeszedł [końcowe CI](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49170565173): 4/4 warianty, Ubuntu po 108 zaliczonych testów, Windows po 107 zaliczonych i jednym przewidzianym pominięciu, łącznie po 108. Na MOON zbudowano i zainstalowano 0.1.2 w oddzielnym środowisku; pełny zestaw z izolacją interpretera zaimportował zainstalowany pakiet i uzyskał 107 zaliczeń oraz jedno przewidziane pominięcie. Wszystkie 23 pliki kodu i zasobów odpowiadały natywnemu checkoutowi wskazanego commitu. [Pokwitowanie i pełny log](maintenance-0.1.2/README.md) dokumentują instalację i jej zakres. Weryfikacja nie wykonywała nowych wywołań rzeczywistych modeli.

## Polska dokumentacja

Dokumenty przeznaczone do czytania przetłumaczono bezpośrednio pod dotychczasowymi adresami, w tym ANALYST, MARKERS, PERCEPTION, STRUCTURAL_ADVANTAGE i kontrakt. Oryginały pozostają dostępne w historii Git pod commitem kwalifikacji. Polecenia, bloki kodu, pola API i wartości pomiarowe zachowano.

Tłumaczenie nastąpiło po kwalifikacji. Oryginalne manifesty zamrożenia i przeglądu tekstu należy weryfikować względem wskazanego historycznego commitu. Różnice wynikające z tłumaczenia opisuje [rejestr zmian redakcyjnych](EDITORIAL_CHANGES.json). W tamtym commicie dokumentacyjnym nie zmieniono kodu wykonywalnego, testów, protokołu, progów ani wyników eksperymentu. Późniejsze scalenie poprawki transportu zmieniło kod wykonywalny i testy; nie zmienia zachowanych wyników ani manifestów kwalifikacji 0.1.1.
