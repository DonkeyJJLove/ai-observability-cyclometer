# Stan po publikacji

Kwalifikacja v2 wersji 0.1.1 zaliczyła 17/17 bramek i pozostaje związana z [oryginalnym commitem b16acd6](https://github.com/DonkeyJJLove/ai-observability-cyclometer/commit/b16acd67ff8fd13b455e5afb45b28d9acf9f9946). Jest wynikiem z określonych warunków i zamrożenia, a nie stwierdzeniem braku wszystkich błędów.

## Dodatkowe CI i poprawka

[Pierwsze CI](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49165447092) zaliczyło oba warianty Ubuntu z Pythonem 3.11 i 3.13. Oba warianty Windows wykazały błąd odbioru odpowiedzi 503 przy przeciążeniu: 106 testów, 104 zaliczone, jeden błąd i jedno właściwe pominięcie POSIX. Wcześniejszy wynik natywny na MOON pozostaje zachowany.

[Poprawka w PR #1](https://github.com/DonkeyJJLove/ai-observability-cyclometer/pull/1) stosuje ograniczone etapowe zamknięcie połączenia, zachowuje ścisłe wymaganie 503 i limit równoległych żądań. [CI poprawki](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49166101688) zaliczyło 4/4 warianty: po 108 testów, z jednym właściwym pominięciem POSIX na Windows. Dane podsumowuje [POST_PUBLICATION_CI.json](POST_PUBLICATION_CI.json).

Poprawka pozostaje odrębnym kandydatem. Nowej kwalifikacji modelowej nie uruchomiono; wynik 17/17 oraz pomiar tokenów v2 nie zostały przypisane do zmienionego kodu. Kod głównej gałęzi zachowuje implementację z kwalifikacji, wraz z jawnym ograniczeniem ujawnionym przez późniejsze CI.

## Polska dokumentacja

Dokumenty przeznaczone do czytania przetłumaczono bezpośrednio pod dotychczasowymi adresami, w tym ANALYST, MARKERS, PERCEPTION, STRUCTURAL_ADVANTAGE i kontrakt. Oryginały pozostają dostępne w historii Git pod commitem kwalifikacji. Polecenia, bloki kodu, pola API i wartości pomiarowe zachowano.

Tłumaczenie nastąpiło po kwalifikacji. Oryginalne manifesty zamrożenia i przeglądu tekstu należy weryfikować względem wskazanego historycznego commitu. Bieżące różnice dokumentacji opisuje [rejestr zmian redakcyjnych](EDITORIAL_CHANGES.json). Nie zmieniono kodu wykonywalnego, testów, protokołu, progów ani wyników eksperymentu.
