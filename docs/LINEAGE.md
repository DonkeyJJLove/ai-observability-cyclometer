# Pochodzenie i granice deklaracji

Autorem koncepcji i projektu jest Sebastian Wieremiejczyk / DonkeyJJLove. Wcześniejsze prace Meta-BOM, DO-T oraz badania kontrolera na MOON motywują rozdzielenie percepcji od autorytetu, wiązanie dowodu z obiektem i chwilą, analizę relacji oraz warunkowe pomijanie redundantnych obserwacji.

Ten produkt ma nową, samodzielną implementację magazynu, adapterów, proxy, analityka i interfejsów. Nie oznacza to przeniesienia wcześniejszych certyfikatów na nowy kod. Nazwy koncepcji nie dowodzą identyczności mechanizmu. W szczególności aktualny HMAC Store nie jest deklarowany jako niezmieniony historyczny writer M7.

Punkty odniesienia źródeł odczytanych przy przygotowaniu produktu:

| Projekt | Rewizja odniesienia |
| --- | --- |
| [meta-bom-ai](https://github.com/DonkeyJJLove/meta-bom-ai) | `b726348c20462908491f926a9feedf7660834b00` |
| [meta-bom-ai-transactions](https://github.com/DonkeyJJLove/meta-bom-ai-transactions) | `ca095b9ebfd84b835f6b878cb4d4689ab7808a7b` |
| [do-t-log-observatory](https://github.com/DonkeyJJLove/do-t-log-observatory) | `847894dcc51c17a7e0abb26d77bdab867a955eb4` |
| [do-t-semantic-cyclometer](https://github.com/DonkeyJJLove/do-t-semantic-cyclometer) | `3bdebd6f33d760e6ed2fd9523eb969d2fc89d643` |

Historyczny lokalny kontroler posiadał ograniczone wyniki funkcjonalne i wydajnościowe. Osobna hipoteza przyrostowej wartości Bielika względem bazowej reguły nie została w tamtej ocenie potwierdzona; pełny koszt pozostawał nierozstrzygnięty. Dlatego nowy produkt nie używa dawnych liczb operacji, oszczędności lub p99 jako własnego dowodu skuteczności.

Nowa bramka dotyczy jawnego kanału informacji, zachowania deterministycznych ustaleń, rzeczywistego wykorzystania dodatkowego dowodu oraz kosztu tego samego lokalnego modelu na tych samych wejściach. Porównanie z pełnym tracingiem i ze zwykłą kompresją jest obowiązkowe. Neutralny wynik w którymkolwiek dodatkowym porównaniu pozostaje neutralnym wynikiem; nie zmienia definicji sukcesu po pomiarze.

Licencja zachowuje przyjęte przez autora warunki badawczego użycia i własnych prób. Nowe własności kodu, zmieniona konfiguracja i inne modele wymagają własnej walidacji. Repozytorium nie udziela licencji na cudze modele, dane ani biblioteki budowania.
