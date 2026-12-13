# Instrumentowane kierowanie ruchu loopback i znaczniki

Dokumentacja wersji **0.1.1**, po polsku. [Wersja archiwalna wykorzystana przy kwalifikacji](https://github.com/DonkeyJJLove/ai-observability-cyclometer/blob/b16acd67ff8fd13b455e5afb45b28d9acf9f9946/docs/MARKERS.md). Tłumaczenie zachowuje zakres i warunki oryginału.

`MarkerProxy` przekazuje rzeczywiste żądania HTTP do usług jawnie skonfigurowanych
przez operatora. Podpisuje obserwacje wyboru trasy, odpowiedzi backendu oraz błędów.
Dostarcza również nowy identyfikator śladu i wygasający znacznik routingu zarówno
wybranemu backendowi, jak i klientowi wysyłającemu żądanie.

Pierwsze wydanie nasłuchuje wyłącznie na interfejsie loopback i przyjmuje wyłącznie
backendy HTTP na adresach loopback. Znacznik routingu uwierzytelnia deklarację
dotyczącą routingu przy użyciu skonfigurowanego współdzielonego klucza. Nie jest
poświadczeniem uprawniającym do dostępu, pomiarem uruchomionego pliku wykonywalnego
ani dowodem, że klient jest agentem AI.

## Granica zaufania

Ta granica kontroluje następujące nagłówki odpowiedzi i żądań kierowanych do backendu:

| Nagłówek | Znaczenie |
| --- | --- |
| `X-AIOC-Trace` | Nowy losowy identyfikator śladu wygenerowany dla żądania w tym połączeniu. |
| `X-AIOC-Marker` | Podpisana przez proxy deklaracja wiążąca ten ślad z wybranym backendem i skonfigurowaną kohortą. |

Przychodzące kopie tych nagłówków są usuwane. Proxy usuwa również wszystkie
przychodzące nagłówki `X-AIOC-*`, w tym etykiety aktora, oraz nagłówki propagacji,
takie jak `traceparent`, `tracestate`, `baggage`, `X-B3-*`, `X-Request-ID`
i `X-Correlation-ID`. Usuwane są również deklaracje przekazywanego adresu klienta.
Backend nie może zastąpić znacznika ani śladu w odpowiedzi: jego kopie są usuwane,
a proxy dostarcza własne.

Etykiety aktora podane przez klienta nie ustanawiają jego tożsamości. Aktor proxy
ma wartość `unattributed-client` zarówno w znaczniku, jak i w zdarzeniach. Proxy
może zapisać wartość logiczną `client_actor_claimed`, wskazującą obecność nagłówka
aktora, ale nie zachowuje treści tego nagłówka.

W przypadku znanego przepływu pracy AI należy osobno instrumentować producenta,
używając jego własnej skonfigurowanej tożsamości producenta i klucza. Po zakończeniu
żądania producent może podpisać zdarzenie swojego działania ze zwróconym
`X-AIOC-Trace`. Udostępnia to wspólny ślad do korelacji. Skonfigurowane poświadczenie
producenta dostarcza informacji o pochodzeniu AI; zgodność śladu, znacznik, nagłówek
HTTP ani opinia modelu nie zmieniają klienta o nieustalonej tożsamości
w zweryfikowanego aktora AI. Korelacja śladów nie dowodzi też niezależnie każdej
deklarowanej relacji przyczynowej.

Pole `attributes.marker.verified` zdarzenia jest wiarygodne wyłącznie wtedy, gdy
całe zdarzenie ma poprawne poświadczenie od skonfigurowanego producenta będącego
obserwatorem. Analizator relacji wykonuje tę kontrolę. Importowany JSON deklarujący
`verified: true` nie może sam ustanowić takiego zaufania.

## Interfejs Pythona

```python
from ai_observatory.markers import MarkerCodec
from ai_observatory.proxy import MarkerProxy

codec = MarkerCodec(observer_key, issuer="load-balancer", ttl_seconds=300)
token = codec.issue("trace-123", "unattributed-client", "backend-123")
verification = codec.verify(token, trace_id="trace-123")

proxy = MarkerProxy(
    ["http://127.0.0.1:8001", "http://127.0.0.1:8002"],
    observer_key,
    store.append,
    host="127.0.0.1",
    port=0,
    policy="round_robin",
    timeout=10,
    max_body_bytes=1048576,
    max_inflight=32,
    producer_id="load-balancer",
    cohort="baseline",
)
info = proxy.start()
print(info["url"])
# The operator or an instrumented client makes requests to info["url"].
# Keep the process running for the required observation period.
# When the observation period ends:
proxy.stop()
```

`observer_key` jest prywatną wartością typu `bytes`, zawierającą co najmniej
32 kryptograficznie losowe bajty. `store` to otwarty `Store` z osobno zarządzanym
kluczem magazynu. Oba klucze należy zachowywać w prywatnej konfiguracji operatora
pomiędzy ponownymi uruchomieniami; przykładowe klucze w testach są wyłącznie danymi
testowymi. Dokumentacja wdrożenia i CLI opisuje trwałą konfigurację systemu oraz
cykl życia usługi.

`event_sink` jest funkcją wywoływalną o ograniczonym koszcie, bezpieczną w użyciu
wielowątkowym, taką jak `Store.append`. Proxy wywołuje ją synchronicznie
z podpisanym, znormalizowanym zdarzeniem. Jeżeli obserwacji wyboru trasy nie można
zapisać, proxy zwraca `503` przed przekazaniem żądania. Jeżeli zapis zawiedzie po
dotarciu żądania do backendu, zwiększa `event_sink_errors`; nie ponawia żądania.
Własna funkcja odbierająca zdarzenia musi szybko kończyć działanie i nie może
wywoływać `stop()` z wnętrza procedury obsługi żądania. Dostarczony trwały magazyn
jest przeznaczony do odbierania zdarzeń w rzeczywistym wdrożeniu.

`start()` jest idempotentne podczas działania. Zwraca `host`, `port`, `url`,
`policy`, `cohort`, `producer_id`, `max_inflight` oraz listę `backends`, zawierającą
publiczne identyfikatory backendów i skonfigurowane adresy URL. `address` jest parą
`(host, port)`. `stop()` jest idempotentne: zamyka gniazda nasłuchujące oraz aktywne
gniazda klientów i backendów, a następnie czeka na zakończenie wątków roboczych.
Klasa obsługuje również menedżer kontekstu `with MarkerProxy(...) as proxy:`.
Zatrzymaną instancję można ponownie uruchomić; port przydzielany dynamicznie może
zmienić się po ponownym uruchomieniu.

Argument konstruktora `trusted_producers` jest przyjmowany dla zachowania wspólnego
interfejsu systemu, ale nie pozwala proxy ufać przychodzącym deklaracjom. Zaufanie
należy skonfigurować po stronie czytnika lub analizatora zdarzeń. Dla domyślnej
tożsamości proxy wpis zaufania ma postać:

```python
trusted_producers = {
    "load-balancer": {
        "key_hex": observer_key.hex(),
        "actor_kind": "observer",
        "component_id": "load-balancer",
    },
}
```

Własna wartość `producer_id` zmienia producenta poświadczenia zdarzenia oraz
wystawcę znacznika. Komponent pozostaje `load-balancer`. Należy skonfigurować
odpowiadający mu wpis producenta. Klucz obserwatora musi być odrębny od każdego
klucza używanego przez aktora AI.

## Format znacznika i weryfikacja

Token składa się z trzech części rozdzielonych kropkami: `v1`, kanonicznego JSON
zakodowanego jako base64url bez dopełnienia oraz skrótu HMAC-SHA256 w base64url.
HMAC wiąże wersję i zakodowaną zawartość przy użyciu separatora domeny właściwego
dla znaczników, odrębnego od formatu poświadczeń zdarzeń.

| Klucz zawartości | Pole wyniku weryfikacji | Wartość |
| --- | --- | --- |
| `v` | `version` | Liczba całkowita `1`. |
| `iss` | `issuer` | Skonfigurowana tożsamość wystawcy. |
| `tid` | `trace_id` | Identyfikator śladu wygenerowany przez proxy. |
| `aid` | `actor_id` | Klasyfikacja aktora na tej granicy, obecnie `unattributed-client`. |
| `bid` | `backend_id` | Identyfikator backendu wybranego dla tego żądania. |
| `coh` | `cohort` | Skonfigurowana bezpieczna etykieta kohorty. |
| `iat` | `issued_at` | Czas wystawienia Unix jako liczba całkowita. |
| `exp` | `expires_at` | Czas wygaśnięcia Unix jako liczba całkowita. |

Token jest czytelny, dlatego identyfikatory nie mogą zawierać sekretów. Ograniczono
je do 1–128 znaków ASCII: pierwszym znakiem musi być litera lub cyfra, a po nim mogą
występować litery, cyfry albo `_ . : @ / -`. Nie ma pola na dowolne metadane.
Tokeny mają limit 4096 znaków, a ich zdekodowana zawartość JSON — 2048 bajtów.

Weryfikacja uwierzytelnia podpis oraz sprawdza dokładny schemat, wersję, kanoniczne
kodowanie, skonfigurowanego wystawcę, bezpieczne identyfikatory, czas wystawienia
i wygaśnięcie. Odrzuca powtórzone deklaracje, niekanoniczne kodowanie, nieznane pola,
czas wystawienia w przyszłości oraz tokeny po terminie ważności. Dokładnie
w sekundzie wygaśnięcia token jest już nieważny. Okres ważności wystawianych
tokenów może wynosić 1–86400 sekund; domyślnie wynosi 300. Jeżeli podano oczekiwany
`trace_id`, musi być identyczny. Zegar maszyny jest częścią tego założenia zaufania.

Pomyślna weryfikacja zwraca `verified: true`, `reason: "ok"` oraz pola pokazane
powyżej. Niepowodzenie zwraca wyłącznie `verified: false` i ograniczony kod
przyczyny, taki jak `invalid_signature`, `expired`, `issuer_mismatch` albo
`trace_mismatch`. Niezaufane deklaracje nigdy nie są kopiowane do wyniku
nieudanej weryfikacji. Znacznik wystawiony z jednym skonfigurowanym kluczem nie
przechodzi weryfikacji przy użyciu innego klucza.

Proxy zapisuje zweryfikowane deklaracje w chwili obserwacji, a nie sam token
znacznika. Późniejsze wygaśnięcie nie unieważnia podpisu historycznego zdarzenia.
Czytniki nadal muszą weryfikować to zdarzenie za pomocą odpowiedniego klucza
obserwatora. HMAC ze współdzielonym kluczem nie zapewnia niezależnej
niezaprzeczalności: każda strona posiadająca ten sam klucz może utworzyć poprawny
znacznik lub poświadczenie we właściwej domenie tego klucza.

## Konfiguracja backendów i kierowanie ruchu

Należy skonfigurować od 1 do 32 adresów URL backendów. Obsługiwane cele to numeryczne
adresy loopback, takie jak `127.0.0.1` i `[::1]`, albo dokładna nazwa hosta
`localhost`, kanonizowana do `127.0.0.1` bez rozwiązywania nazwy przez DNS. Hosty
spoza loopback, inne nazwy domenowe, dane uwierzytelniające, ciągi zapytania,
fragmenty oraz schematy inne niż HTTP są odrzucane. Odrzucane są też powtórzone
kanoniczne adresy URL. Ścieżka w URL może określać stały prefiks:
`http://127.0.0.1:8001/v1` połączone z `/chat/completions` kieruje żądanie do
`/v1/chat/completions`.

Identyfikator backendu jest stabilnym, skróconym skrótem SHA-256 jego kanonicznego
skonfigurowanego adresu URL. Identyfikuje to skonfigurowany cel; nie dowodzi,
jaki program, obraz kontenera lub model jest tam uruchomiony. Tam, gdzie te
rozróżnienia mają znaczenie, należy korzystać z inwentarza komponentów i odrębnego
poświadczania pochodzenia.

Obsługiwane są dwie polityki routingu:

- `round_robin` wybiera kolejne backendy w kolejności konfiguracji, z ochroną blokadą.
- `trace_hash` deterministycznie przypisuje nowo wygenerowany ślad i skonfigurowaną
  kohortę do jednego backendu. Klient nie może dostarczyć śladu używanego do wyboru.

Kohorta jest etykietą konfiguracyjną, nigdy instrukcją z przychodzącego żądania.
Obie polityki wybierają wyłącznie spośród jawnie skonfigurowanych backendów.
Nie wysyłają prób sprawdzających stan usług, nie odkrywają nowych celów, nie
wprowadzają opóźnień, nie modyfikują treści komunikatów aplikacji ani nie generują
dodatkowego ruchu aplikacyjnego. Awaria backendu jest odnotowywana przy wybranym
backendzie; nie powoduje ponowienia ani przełączenia na inny backend.

## Zachowanie HTTP i ograniczenia

Proxy przyjmuje żądania HTTP/1.0 i HTTP/1.1, w których cel ma postać `origin-form`.
Obsługuje `GET`, `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE` i `OPTIONS`; nie obsługuje
`CONNECT`, `TRACE`, celów w postaci bezwzględnych adresów URL ani zmiany protokołu
przez mechanizm upgrade. Każde połączenie obsługuje jedno żądanie i zostaje zamknięte.
Nie ma trybu WebSocket, HTTP/2 ani przezroczystego strumieniowania SSE. Odpowiedzi
są buforowane przed dostarczeniem, w ramach skonfigurowanego limitu treści.
Jest to odpowiednie dla API JSON o ograniczonym rozmiarze i niestrumieniowych
żądań zgodnych z interfejsem OpenAI.

| Ograniczenie | Wartość domyślna i dozwolona konfiguracja |
| --- | --- |
| Jednoczesne przyjęte połączenia | 32; konfigurowalne od 1 do 128. |
| Kolejka oczekujących połączeń gniazda nasłuchującego | Dwukrotność limitu przyjętych połączeń, co najmniej 8 i najwyżej 128. |
| Rozmiar treści | 1 MiB osobno dla każdego żądania i odpowiedzi; konfigurowalne od 1 bajtu do 16 MiB. |
| Bajty nagłówków | Łącznie 32 KiB i 8 KiB na wiersz nagłówka. |
| Cel żądania | 8 KiB. |
| Limit czasu fazy | 10 sekund; konfigurowalne od 0,05 do 60 sekund. |

Limit czasu osobno ogranicza odczyt nagłówków, odczyt treści żądania oraz całą
operację komunikacji z backendem. Powolne dostarczanie kolejnych bajtów przez
backend nie może przedłużać tej fazy w nieskończoność. Te ograniczenia faz nie
stanowią jednej gwarancji czasu całej obsługi: żądanie może wykorzystać kilka faz
oraz ograniczoną pracę magazynu. Zużycie pamięci rośnie wraz z limitem przyjętych
połączeń i limitem treści, dlatego należy dostosować je do hosta i oczekiwanego
obciążenia. Przy przeciążeniu zwracane jest `503` bez tworzenia kolejnego wątku
obsługi żądania. Przekroczenie terminu odczytu nagłówków zamyka połączenie
i zapisuje obserwację przekroczenia czasu.

W tym wydaniu nagłówki żądania `Transfer-Encoding` i `Expect` są odrzucane.
Powtórzony lub niepoprawny `Content-Length` jest odrzucany. Kodowanie odpowiedzi
`chunked` jest dekodowane w ramach limitu odpowiedzi; niejednoznaczne wyznaczanie
granic odpowiedzi i niekompletna treść względem zadeklarowanego rozmiaru są
odrzucane. `HEAD` zachowuje długość zasobu podaną przez backend, nie wysyłając
treści. Proxy odtwarza nagłówki `Host`, długości i granic komunikatu, znacznika,
śladu oraz połączenia, a po obu stronach usuwa nagłówki hop-by-hop i nagłówki
wskazane przez `Connection`.

Zwykłe nagłówki aplikacyjne, w tym nagłówki uwierzytelniania do backendu
i ciasteczka, mogą być przekazywane. Ich wartości są wykluczone ze zdarzeń.
Przekierowania są zwracane wywołującemu bez podążania za nimi. Bezpośrednie
połączenia gniazdowe do adresów numerycznych ignorują zastane zmienne środowiskowe
proxy HTTP. Żadna operacja komunikacji z backendem nie jest automatycznie
ponawiana, również POST, podczas którego połączenie zostanie zerwane po
potencjalnym wykonaniu skutku przez backend. Aplikacja wywołująca pozostaje
odpowiedzialna za własną idempotencję i politykę ponawiania.

Typowe wyniki to `400` dla niepoprawnego wyznaczenia granic komunikatu lub celu,
`405` dla nieobsługiwanej metody, `408` dla przekroczenia czasu odczytu treści
żądania, `413` dla zbyt dużej treści żądania, `417` dla żądania z nagłówkiem
oczekiwania oraz `431` dla zbyt dużych nagłówków. Błędy połączenia z backendem,
protokołu, wyznaczania granic odpowiedzi i jej rozmiaru zwracają `502`;
przekroczenie czasu komunikacji z backendem zwraca `504`. Odmowa z powodu limitu
współbieżności, nieudany zapis początkowej obserwacji lub zatrzymanie przez
operatora zwracają `503`, gdy nadal można wysłać odpowiedź. Treści błędów używają
stałych kategorii i nigdy nie zawierają tekstu wyjątku ani treści komunikatów
backendu.

## Obserwacje i widoczność operacyjna

Proxy podpisuje znormalizowane zdarzenia z `source: "proxy"`,
`component_id: "load-balancer"`, `actor_id: "unattributed-client"`, wygenerowanym
identyfikatorem śladu oraz skonfigurowanym producentem będącym obserwatorem:

| Zdarzenie | Obserwacja |
| --- | --- |
| `http.route` | Backend wybrany przed przekazaniem żądania, wraz z metodą, polityką, kohortą, liczbą bajtów i zweryfikowanymi deklaracjami znacznika. |
| `http.response` | Odpowiedź HTTP backendu odebrana w ramach ograniczeń, wraz ze statusem, liczbą bajtów treści i czasem trwania. |
| `http.error` | Odrzucone żądanie, nieudana próba przekazania, błąd dostarczenia do klienta albo przekroczenie czasu przyjmowania połączenia lub odczytu nagłówków. |

Zdarzenia odpowiedzi i błędów przekazywania wskazują zdarzenie wyboru trasy przez
`parent_id`. Odpowiedź backendu jest zapisywana jako `received`; nie jest to
stwierdzenie, że klient odebrał całą odpowiedź. Wykryty błąd dostarczenia do klienta
powoduje dodatkową obserwację błędu. Odrzucone żądania bez wybranej trasy nie mają
znacznika backendu. Odmowa z powodu przeciążenia może zostać zaobserwowana przed
odczytaniem jakichkolwiek metadanych żądania HTTP.

Zdarzenia nie zawierają surowej treści, surowego celu żądania, wartości parametrów
zapytania, wartości autoryzacji, ciasteczek, tokenu znacznika ani treści etykiety
aktora klienta. Skrót SHA-256 celu żądania i wartość logiczna wskazująca obecność
zapytania umożliwiają ograniczone porównania bez zachowywania jawnego tekstu celu.
Skrót nie jest szyfrowaniem: wartości o małej entropii nadal można odgadnąć,
dlatego metadane operacyjne należy traktować jako dane prywatne.

`stats()` raportuje liczniki żądań, odpowiedzi, błędów i odrzuceń, połączenia
aktywne i odrzucone z powodu przeciążenia, liczbę bajtów treści, wybory trasy dla
poszczególnych backendów, błędy odbiornika zdarzeń oraz nieobsłużone błędy procedur
obsługi. Liczniki wyboru trasy uwzględniają wybór dokonany przed odmową zapisu
przez odbiornik zdarzeń. Liczniki opisują czas życia tego procesu i nie zastępują
trwałych dowodów w postaci zdarzeń. Awaria odbiornika może pozostawić lukę
w obserwacjach; licznik zachowuje widoczność tego ograniczenia. Domyślne logowanie
dostępu HTTP jest wyłączone, aby nie zachowywać adresów URL, nagłówków ani
niebezpiecznych szczegółów wyjątków w drugim kanale logowania.

## Weryfikacja

Rzeczywiste lokalne testy akceptacyjne HTTP można uruchomić poleceniem:

```bash
python -m unittest discover -s tests -p test_proxy.py -v
```

Testy tworzą własne tymczasowe backendy loopback. Sprawdzają modyfikację
i wygaśnięcie znaczników, kontrolę deklaracji i schematu, rzeczywiste kierowanie
ruchem round-robin, spójność trace-hash, fałszowanie nagłówków przez klienta
i backend, podpisane zdarzenia obserwatora, wykluczenie sekretów, prefiksy ścieżek,
ignorowanie zastanej konfiguracji proxy, brak podążania za przekierowaniami,
nieponawianie POST o niejednoznacznych skutkach, terminy, limity żądań i odpowiedzi,
nieobsługiwane sposoby wyznaczania granic komunikatów, ograniczenie przyjmowania
połączeń, błędy odbiornika zdarzeń przed przekazaniem żądania oraz uporządkowane
zatrzymanie podczas nieukończonego odczytu treści odpowiedzi backendu. Nie łączą się
z celami zewnętrznymi ani nie dostarczają dowodu ogólnej skuteczności wykrywania AI.
