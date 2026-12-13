# Lokalny analityk i pętla obserwacji

Dokumentacja wersji **0.1.1**, po polsku. [Wersja archiwalna wykorzystana przy kwalifikacji](https://github.com/DonkeyJJLove/ai-observability-cyclometer/blob/b16acd67ff8fd13b455e5afb45b28d9acf9f9946/docs/ANALYST.md). Tłumaczenie zachowuje zakres i warunki oryginału.

Analityk łączy deterministyczną analizę relacji z opcjonalną interpretacją przez lokalny model językowy kontrolowany przez operatora. Jego zadaniem jest wyjaśnianie dowodów i wskazywanie przydatnych dodatkowych obserwacji wewnątrz istniejącego magazynu logów. Nie jest uniwersalnym detektorem AI, autonomicznym narzędziem badania zewnętrznych systemów ani źródłem zweryfikowanej tożsamości aktora.

## Interfejsy wykonawcze

```python
from ai_observatory.llm import LocalModelClient
from ai_observatory.analyst import run_analysis

client = LocalModelClient(
    "http://127.0.0.1:18772/v1",
    model=None,             # The server may select its loaded model.
    timeout=30,
    max_tokens=512,
)

case = run_analysis(
    store,
    client,
    filters={"actor_id": "worker-a"},
    limit=20,
    trusted_producers=operator_trust_configuration,
    max_rounds=2,
    observation_budget=500,
    perception_mode="predictive_context",
    initial_after_seq=0,
)
```

`store` jest już skonfigurowanym obiektem `Store`. Konfiguracja zaufania pozostaje wewnątrz aplikacji i nigdy nie trafia do promptu modelu. Przekazanie `client=None` tworzy i utrwala deterministyczny przypadek analityczny z `model_used=false` oraz `degraded_reasons=["model_not_configured"]`.

`LocalModelClient.complete(messages, purpose=..., temperature=0)` zwraca słownik z polami `text` i `receipt`. Błędy transportu lub serwera zwracają pusty tekst i pokwitowanie błędu; nieprawidłowe argumenty konstruktora lub żądania powodują `ValueError`, zanim nastąpi próba wysłania żądania. Analityk przechwytuje wyjątki klienta i zapisuje przypadek w trybie ograniczonym. Dokładny wyjątek środowiska wykonawczego `local_model_hourly_budget_exhausted` zostaje zachowany jako odrębny błąd budżetu, bez kopiowania dowolnej treści wyjątków.

## Rzeczywisty przebieg

1. Pobranie `Store.checkpoint()["last_seq"]`. Każde pozyskane zdarzenie musi mieścić się w tej niezmiennej górnej granicy sekwencji. Zdarzenia dopisane podczas pracy modelu nie mogą po cichu wejść do przypadku.
2. Odczyt ograniczonej początkowej liczby wierszy z zastosowaniem filtrów operatora i zachowaniem rosnącej kolejności sekwencji magazynu. Wykonanie deterministycznej analizy relacji oraz niezależnej weryfikacji poświadczeń skonfigurowanych producentów.
3. Przekazanie lokalnemu modelowi ograniczonej reprezentacji dowodów, ustaleń dotyczących relacji, identyfikatorów zweryfikowanych dowodów AI, pozostałego budżetu i katalogu obserwacji.
4. Walidacja każdej obserwacji proponowanej przez model. Wykonanie przyjętych wyborów wyłącznie przez stały, parametryzowany interfejs `Store.query`. Przekazanie modelowi nowych obserwacji i przyczyn odmowy. Możliwe są najwyżej dwie rundy obserwacji.
5. Zażądanie końcowej interpretacji z cytowaniami, walidacja jej JSON, cytowań i atrybucji, a następnie utrwalenie całego przypadku przez `Store.save_case`.

`initial_after_seq` wybiera początkowy kursor pierwszej strony. Nie zabrania obserwacji historycznych: dozwolone zapytania katalogowe nadal mogą pozyskać wcześniejsze zdarzenia z zastosowaniem pierwotnych filtrów i zamrożonej górnej granicy. Wewnętrzne pokwitowania ewidencyjne przypadków i SBOM, tworzone przez bazę danych, są wyłączone z dowodów przebiegu działania, lecz jawnie wliczają się do budżetów wierszy. Wejściowe etykiety źródła nie mogą oznaczyć zewnętrznego zdarzenia jako wewnętrznego; pochodzenie nadaje magazyn.

Końcowy prompt modelu zachowuje nowo pozyskane zdarzenia i wszystkie cytowania ustaleń deterministycznych, z pełnymi szczegółami istotnymi dla bezpieczeństwa. [Selektor kontekstu predykcyjnego](PERCEPTION.md) może zastąpić certyfikowane powtarzalne szczegóły dokładnym rejestrem wystąpień, podczas gdy każdy surowy pozyskany wiersz nadal przechodzi kontrole deterministyczne i kontrole pochodzenia. Kontekst modelu jest ograniczony do 48 000 znaków; wymagana nowa treść nie jest po cichu przycinana. Kontekst, który nie mieści się w limicie, powoduje jawne przejście na wynik deterministyczny. Pokwitowania rejestrują dokładne identyfikatory zdarzeń przekazane w każdym wywołaniu. Końcowe cytowanie musi wskazywać pełny wiersz albo poprawnie reprezentowane wystąpienie w końcowym kontekście modelu.

Oba tryby używają tej samej dokładnej tabeli kolumn i słownika profili pochodzenia, aby unikać powtarzania nazw pól. Każda merytoryczna wartość zdarzenia prezentowana modelowi jest zachowana; selektor sprawdza, czy dekodowanie każdej z reprezentacji odtwarza tę samą projekcję. Standardowe zastrzeżenia dotyczące zaufania pojawiają się raz we wspólnym komunikacie systemowym, a pełny autorytatywny wynik deterministyczny pozostaje w przypadku. Limit znaków nie gwarantuje zmieszczenia się w tokenowym oknie kontekstu serwera. Kwalifikacja wdrożenia sprawdza wyrenderowany szablon rozmowy przy użyciu rzeczywistego tokenizera; odmowa serwera wynikająca z pojemności jest rejestrowana jako błąd prowadzący do trybu ograniczonego, bez przycinania dowodów ani zmiany rozmiaru modelu.

## Katalog obserwacji tylko do odczytu

Każde żądanie musi wskazywać już pozyskane zdarzenie. Wybrana pozycja katalogu pobiera wymagany dokładny filtr z tego zdarzenia kotwiczącego.

| Pozycja katalogu | Wymagany filtr pobierany ze zdarzenia kotwiczącego | Zamierzona obserwacja |
| --- | --- | --- |
| `trace_context` | `trace_id` | Kontynuowanie lub przegląd obserwowanego śladu. |
| `session_context` | `session_id` | Przegląd obserwowanej sesji. |
| `actor_history` | `actor_id` | Przegląd dalszej aktywności obserwowanego aktora. |
| `component_activity` | `component_id` | Przegląd dalszej aktywności związanej z obserwowanym komponentem. |

Przykładowa propozycja modelu:

```json
{
  "additional_observations": [
    {
      "catalog": "trace_context",
      "anchor_event_id": "event-2",
      "direction": "after",
      "limit": 25,
      "filters": {},
      "reason": "Check later outcomes within the same trace."
    }
  ]
}
```

Wymagane są wyłącznie `catalog` i `anchor_event_id`. Domyślny kierunek to `after`, a domyślny limit wynosi 25. `after` zaczyna za najpóźniejszym aktualnie obserwowanym pasującym zdarzeniem, co pozwala propozycji pozyskać rzeczywiście nowe wiersze zamiast powtarzać początkowe zapytanie. `before` odczytuje ograniczony zbiór wcześniejszych pasujących wierszy w kolejności rosnącej; nie gwarantuje najbliższych poprzedzających wierszy, jeżeli ograniczone zapytanie nie może do nich dotrzeć. Wybór, który nie dostarcza nowych dowodów, odnotowuje to ograniczenie.

Opcjonalne filtry są ograniczone do `actor_id`, `session_id`, `trace_id`, `event_type`, `component_id`, `since` i `until`. Filtry operatora zawsze pozostają w mocy. Dokładne wartości filtrów muszą już występować w pozyskanych dowodach, a filtry czasu wymagają strefy czasowej i mogą wyłącznie zawężać okno czasowe operatora. Nieznane pola, nieznane zdarzenia kotwiczące, nieobserwowane wartości, szerszy zakres oraz pozycje nieobecne w katalogu są odrzucane. Są to selektory lokalnego magazynu; nigdy nie inicjują kontaktu z aktorem ani komponentem.

Model nie ma narzędzia powłoki, SQL, dostępu do plików, adresów URL, sieci, konfiguracji ani dowolnych funkcji. Takie pola i żądania użycia narzędzi są odrzucane. Wybór obserwacji nie upoważnia do żadnej zmiany obserwowanego systemu.

## Budżety i ścisła obsługa wejścia

| Granica | Maksimum lub zachowanie |
| --- | --- |
| Rundy obserwacji | 2; wywołujący może wybrać 0, 1 lub 2. |
| Wybory w rundzie | 3. Propozycja przekraczająca limit jest odrzucana. |
| Wiersze na wybór | 100. Efektywny limit jest zmniejszany do pozostałego budżetu wierszy. |
| Łączny budżet pozyskania | 500 zwróconych wierszy, w tym wiersze początkowe, duplikaty oraz wiersze wyłączone przez granicę snapshotu. |
| Wiersze początkowe | `min(limit, observation_budget)`; `limit` jest sprawdzany w zakresie od 1 do 5000. |
| Wywołania modelu | Najwyżej dwa wywołania obserwacyjne i jedno wywołanie oceny, z uwzględnieniem budżetów wywołań środowiska wykonawczego. |
| Ciało żądania HTTP | 512 KiB. |
| Ciało odpowiedzi HTTP | 1 MiB plus jeden bajt służący do wykrycia przekroczenia limitu. |
| Tekst modelu | 32 768 znaków. |
| Termin zakończenia wywołania | Skonfigurowany dodatni limit czasu, najwyżej 120 sekund; termin przerywa również powolny strumień nagłówków lub ciała. |
| Wyjściowy JSON | Ograniczone głębokość, liczba węzłów, wielkość liczb całkowitych i tekst; powtórzone klucze, liczby niebędące wartościami skończonymi oraz nieprawidłowy Unicode są odrzucane. |

Akceptowany jest pojedynczy kompletny blok JSON w ogrodzeniu Markdown, w tym odpowiedź ` ```json ` z lokalnej usługi zgodnej z Bielikiem. Instrukcje dopisane na końcu, proza otaczająca obiekt, niekompletne ogrodzenia, dodatkowe obiekty najwyższego poziomu i dodatkowe pola schematu są odrzucane. Odpowiedź serwera z `finish_reason="length"` jest traktowana jako ucięta i nie może stać się zaakceptowaną oceną.

Klient akceptuje HTTP(S) z literalnymi adresami loopback i zapis `localhost`, który mapuje bezpośrednio na `127.0.0.1`. Nie podąża za przekierowaniami, nie rozwiązuje dowolnych nazw hostów, nie odczytuje zmiennych środowiskowych proxy ani nie wysyła poświadczenia API. Dane uwierzytelniające w URL, ciągi zapytania i fragmenty są odrzucane.

## Ocena i wiążące ustalenia o pochodzeniu

Zaakceptowana interpretacja ma następującą postać:

```json
{
  "summary": "The later event records a completed workflow stage.",
  "attribution": "insufficient_evidence",
  "findings": [
    {
      "code": "model_observation",
      "severity": "info",
      "explanation": "The acquired log records completion; it does not establish AI authorship.",
      "evidence_ids": ["event-4"]
    }
  ],
  "tracking_decisions": [
    {
      "event_id": "event-4",
      "actor_id": "worker-a",
      "component_id": "component-a",
      "trace_id": "trace-a",
      "provenance": "unknown",
      "verified": false
    }
  ],
  "limitations": ["Only the scoped log events were observed."]
}
```

Model musi dokładnie skopiować deterministyczną atrybucję. Każde ustalenie musi cytować 1–20 różnych identyfikatorów zdarzeń widocznych dla modelu. Nieznane lub pominięte identyfikatory, wymyślone kody ustaleń, nieprawidłowe poziomy istotności i próby zmiany atrybucji unieważniają całą ocenę modelu. Zachowawcza kontrola prozy angielskiej i polskiej odrzuca również jawne stwierdzenia zweryfikowanej aktywności AI bez poświadczenia. Ta kontrola tekstu jest dodatkowym zabezpieczeniem, a nie kompletnym weryfikatorem semantycznym dowolnego języka.

`tracking_decisions` jest niezależnie walidowane przez `tracking.validate_tracking`. Każda krotka musi zawierać dokładnie sześć pokazanych pól, odpowiadać cytowanemu, pozyskanemu surowemu zdarzeniu oraz wynikowi ponownej weryfikacji skonfigurowanego producenta. Błędne pole, wartość weryfikacji inna niż logiczna, nieznane lub niecytowane zdarzenie, dodatkowe pole, powtórzone zdarzenie albo sprzeczna krotka powodują odrzucenie całej oceny modelu. Żadna proza nie jest parsowana jako punktowana decyzja śledzenia. Starsze odpowiedzi bez tego pola mogą zachować ograniczoną interpretację z cytowaniami, ale są jawnie oznaczane jako `tracking_scored=false` z `tracking_status="unscored_missing"` i nie mogą spełnić natywnych bramek jakości decyzji.

Autorytatywne pola przypadku `attribution`, `summary` i `findings` zawsze pochodzą z analizy deterministycznej. `summary` ma strukturę podsumowania analizatora deterministycznego. Zaakceptowany tekst modelu znajduje się osobno w `model_assessment` i jest oznaczony jako `interpretation_only=true`; `assessment` wskazuje tę interpretację, gdy jest poprawna, albo jawny zastępczy wynik deterministyczny, gdy interpretacja jest nieprawidłowa lub niedostępna. Żadna niezaufana proza modelu nie zmienia `verified_ai_evidence_ids` ani konfiguracji zaufania do pochodzenia.

`verified_ai_evidence_ids` jest wyliczane przez `verify_event`: zdarzenie musi mieć poprawne poświadczenie od skonfigurowanego producenta, którego `actor_kind` wynosi `ai`, a jego komponent musi odpowiadać skonfigurowanemu komponentowi. Poprawny podpis usługi lub obserwatora nie jest poświadczeniem AI. Deklarowane etykiety, nazwa modelu w wiadomości, podobieństwo zachowania, znaczniki routingu, zadeklarowane komponenty SBOM i opinia analityka nie mogą zastąpić tego wymogu. Mechanizm HMAC zależy od ochrony współdzielonego klucza i prawdomówności instrumentowanego producenta; nie mierzy niezależnie uruchomionego modelu ani nie zapewnia niezaprzeczalności.

Prompt systemowy traktuje każdy ciąg tekstowy logu, opis komponentu i wcześniejszą odpowiedź modelu jako niezaufany dowód. Instrukcje promptu nie stanowią granicy egzekwowania reguł: stały katalog, walidacja zakresu, limity wierszy, kontrole cytowań i niezmienne pola pochodzenia pozostają egzekwowane w kodzie aplikacji.

## Pola audytowe przypadku i pokwitowań

`observation_rounds` zachowuje każdą propozycję, każdy przyjęty lub odrzucony wybór, efektywne zapytanie, identyfikatory zwróconych obserwacji, identyfikatory nowo pozyskanych dowodów oraz `before_evidence_ids`/`after_evidence_ids`. Nieprawidłowe propozycje zachowują ograniczoną surową odpowiedź jako niezaufane dane oraz przyczynę odmowy. `model_rejections` robi to samo dla nieprawidłowych ocen końcowych. Interfejs użytkownika lub klient API korzystający z danych nigdy nie może traktować takiego odrzuconego tekstu jako zaakceptowanego ustalenia.

`model_receipts` zapisuje rzeczywiste skróty SHA-256 żądania i odpowiedzi, liczby bajtów, status, status HTTP, znaczniki czasu rozpoczęcia i zakończenia, czas rzeczywisty trwania, skonfigurowaną i zgłoszoną przez serwer nazwę modelu oraz użycie tokenów, jeżeli serwer je raportuje. Pokwitowanie nie zawiera promptu, ciała odpowiedzi, klucza zaufania ani sekretu API. Jego `context_evidence_ids` to metadane aplikacji pokazujące, jakie dowody otrzymało wywołanie.

Skrót kompletnej odpowiedzi obejmuje odebrane ciało odpowiedzi HTTP. Odpowiedź zbyt duża lub przerwana jest jawnie oznaczana jako `response_hash_scope="received_prefix"`; jej skrótu nie wolno interpretować jako skrótu kompletnej odpowiedzi serwera. Błąd połączenia nie otrzymuje zmyślonego skrótu odpowiedzi ani użycia tokenów. Pokwitowanie diagnostyczne po stronie klienta jest odpowiednio oznaczane i nie wymyśla aktywności sieciowej.

Nazwy modeli i liczby tokenów są metadanymi zgłaszanymi przez serwer. Skróty wykazują, jakie bajty ten klient wysłał i odebrał; nie dowodzą wag modelu, sprzętu, uczciwego wykonania inferencji, zużycia energii ani tożsamości osoby trzeciej.

`model_used=true` oznacza, że zaakceptowano zwalidowaną końcową interpretację modelu. Model mógł zaproponować przydatne obserwacje, zanim jego końcowa odpowiedź nie przeszła walidacji; taki przypadek nadal korzysta z zastępczego wyniku deterministycznego i ustawia `model_used=false`, zachowując rzeczywiste propozycje, pokwitowania i nowo pozyskane dowody. `degraded`, `degraded_reasons` i `model_participation` ujawniają to rozróżnienie.

## Weryfikacja

Lokalne testy z symulowanym serwerem można uruchomić bez żadnej usługi zewnętrznej:

```sh
python -m unittest discover -s tests -p test_analyst.py -v
```

Testy wykorzystują rzeczywistego klienta HTTP, magazyn SQLite, normalizację zdarzeń, weryfikator poświadczeń i pętlę analityka. Obejmują rzeczywiście nowe wiersze pozyskiwane w dwóch rundach, wykorzystanie tych wierszy przez końcowy prompt, utrwalone przypadki, pokwitowania z dokładnymi skrótami bajtów, niezmienne granice sekwencji, rozliczanie zduplikowanych wierszy, limity wierszy i wywołań, odrzucanie żądań przypominających kod wykonywalny, próby rozszerzenia zakresu, wrogą treść logów, sfałszowane lub nieprawidłowe pochodzenie, nieznane cytowania, ścisły JSON, niedostępne modele, ograniczenia lokalnych endpointów i terminy przerywające powolne odpowiedzi.

Te testy potwierdzają zachowanie wobec kontrolowanych, symulowanych odpowiedzi. Wydanie musi osobno przedstawić przebieg kwalifikacji z rzeczywistym lokalnym modelem; testy z symulowanym serwerem nie stanowią twierdzenia, że uczestniczył w nich rzeczywisty model.
