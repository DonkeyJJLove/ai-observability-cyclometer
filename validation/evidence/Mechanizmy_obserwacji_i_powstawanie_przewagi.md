# Proces tropiący proces: mechanizmy obserwacji i powstawanie przewagi

Dokumentacja wersji **0.1.1**, protokół **aioc-conditional-observability-v2**, kwalifikacja z 13 grudnia 2026 r. Przebieg formalny: `6f6c91fb3d0c496095bfaa22de933ddc`.

## Jak czytać tę dokumentację

Obserwator otrzymuje przewagę wtedy, gdy potrafi dostarczyć rozstrzygające relacje, a następnie przedstawić je analitykowi w sprawdzalnej, oszczędnej postaci. Instrumentacja wnosi pomiary: wybraną trasę, korelację zdarzeń i poświadczone deklaracje wykonawców. Cyklometr analizuje układ tych relacji. Warstwa percepcji rozpoznaje potwierdzoną powtarzalność i ogranicza szczegóły przekazywane lokalnemu Bielikowi. Końcowy wniosek musi wskazać konkretny dowód, którego zgodność sprawdza kod.

Można wyobrazić sobie psa tropiącego, któremu przygotowano czytelne i odróżnialne ślady. W tej analogii ślad ma tożsamość, kolejność i sprawdzane pochodzenie. Nos obserwatora nie czyta ukrytej intencji. Rozpoznaje dostępne różnice i wie, gdzie materiał pozostaje niejednoznaczny. Za metaforą stoją jawne pola, funkcje, granice zaufania i pomiary opisane poniżej.

Pierwsze cztery sekcje pokazują powstanie i utrwalenie dowodu. Sekcje 5–8 opisują relacje, predykcję, aktywne pozyskiwanie i kontrolę odpowiedzi. Sekcje 9–12 oddzielają przewagę informacyjną od oszczędności kontekstu, przedstawiają wyniki oraz wyznaczają zakres kolejnych badań. Przykłady objaśniające są oznaczone jako syntetyczne. Liczby pomiarowe pochodzą z [publicznego wyniku kwalifikacji](current/public-summary.json), a ich pełne zestawienie i historia znajdują się w [raporcie dowodowym](README.md).

## 1. Od surowego zapisu do zdarzenia: adaptery, normalizacja i wznowienie pracy

Punktem wyjścia jest rozdzielenie trzech pytań: **co zapisano, skąd pochodzi zapis i jakie wnioski wolno z niego wyciągnąć**. Adapter dostarcza rekord, normalizacja nadaje mu wspólny format, a dalsze mechanizmy oceniają pochodzenie. Sam poprawny JSON ani pole zawierające nazwę modelu nie stanowią dowodu działania AI. Ten podział pozwala przetwarzać również błędne lub mylące deklaracje bez automatycznego uznawania ich za prawdę. [Normalizacja zdarzeń](../../ai_observatory/events.py), [weryfikacja pochodzenia](../../ai_observatory/provenance.py).

Adapter plikowy obsługuje JSONL, zwykły tekst oraz rozpoznawanie formatu. Konfigurowalne mapowanie przenosi wartości z pól źródłowych do wspólnego schematu, przykładowo do `actor_id`, `trace_id`, `component_id` i `event_type`. Ścieżki mapowania służą wyłącznie do odczytu pól słownika; nie są wykonywalnymi wyrażeniami. Zwykła linia tekstu staje się zdarzeniem logowym. Wiadomość przypominająca polecenie dla modelu pozostaje zawartością danych. [Adapter plikowy](../../ai_observatory/adapters.py).

Normalizacja sprawdza typy, rozmiar i strukturę rekordu. Odrzuca między innymi sprzeczne aliasy pól, powtórzone nazwy w JSON oraz liczby nieskończone. Czas otrzymuje jednoznaczny zapis UTC; wejściowy czas kalendarzowy bez strefy jest odrzucany. Limity wielkości rekordu, głębokości i liczby elementów ograniczają koszt przetwarzania. Redakcja rozpoznawanych haseł, tokenów i nagłówków autoryzacji zmniejsza ryzyko utrwalenia sekretów, ale nie gwarantuje wykrycia każdej poufnej wartości. [Reguły normalizacji](../../ai_observatory/events.py).

Wznowienie pracy opiera się na trwałym kursorze: identyfikacji pliku, generacji, pozycji bajtowej i liczniku linii. Adapter najpierw zapisuje zdarzenie w magazynie, a dopiero potem zatwierdza kursor. Jeżeli proces przerwie się pomiędzy tymi operacjami, ponownie odczyta linię. Stabilny identyfikator, wyliczony przy jego braku z tożsamości źródła, generacji, pozycji i skrótu treści, pozwala rozpoznać powtórzenie. Jest to mechanizm ponawianego odczytu z deduplikacją, zależny od zachowania pliku i identyfikatorów. [Kursor i zapis](../../ai_observatory/adapters.py), [obsługa duplikatów](../../ai_observatory/store.py).

```mermaid
flowchart TD
  subgraph E["Granica wejściowa: niezweryfikowana zawartość pliku"]
    F["Kolejna linia"]
  end
  subgraph L["Lokalny adapter i magazyn"]
    N{"Normalizacja poprawna?"}
    S["Transakcja Store lub rozpoznany duplikat"]
    R["Licznik i kategoria odrzucenia"]
    C["Trwały kursor"]
  end
  F --> N
  N -->|tak| S
  N -->|nie| R
  S --> C
  R --> C
  C -->|następny odczyt| F
  S -. "restart przed zapisem kursora: ponowny odczyt" .-> F
```

Niepełna końcowa linia pozostaje do późniejszego odczytu, chyba że jawnie zamknięto wejście. Nadmiernie długa linia jest pomijana w ograniczonych porcjach. Rotację wykrywa się przez tożsamość pliku, skrócenie i kontrolę początkowego fragmentu. Bardzo szybkie skrócenie i odtworzenie pliku z identycznym początkiem może umknąć odpytywaniu. Liczniki przyjęć, duplikatów i odrzuceń opisują rzeczywisty zakres ingestii; nie dowodzą kompletności logowania całego środowiska. [Ograniczenia adaptera](../../ai_observatory/adapters.py).

## 2. Magazyn, pochodzenie i stały zakres analizy

`Store` zapisuje zdarzenia w SQLite, z transakcjami, dziennikiem WAL i ustawieniami trwałości. Odróżnia treść zdarzenia od nadanej lokalnie kolejności, czasu przyjęcia i pochodzenia zapisu. Ponowne przesłanie tego samego identyfikatora oraz zgodnej treści nie tworzy drugiego zdarzenia. Konflikt treści lub pochodzenia pod istniejącym identyfikatorem powoduje odmowę. Zapobiega to zarówno prostemu dublowaniu odczytów, jak i zastępowaniu wcześniejszej obserwacji inną wersją pod tą samą nazwą. [Magazyn zdarzeń](../../ai_observatory/store.py).

Każdy wpis uczestniczy w łańcuchu HMAC. Powiązanie obejmuje kolejność, poprzednie ogniwo, skrót kanonicznej treści, czas przyjęcia i pochodzenie, w kontekście tożsamości magazynu. Przy zachowaniu tajności klucza weryfikacja pozwala wykrywać naruszenia takiego powiązania. **Nie potwierdza jednak prawdziwości treści wejściowego zdarzenia.** Można wiernie i integralnie przechować nieprawdziwą deklarację. [Budowa i weryfikacja łańcucha](../../ai_observatory/store.py).

Dlatego pochodzenie wykonawcy jest oceniane oddzielnie. Poświadczenie obejmuje identyfikator producenta i semantyczną treść zdarzenia. Weryfikacja sprawdza zgodność komponentu, natomiast rodzaj aktora odczytuje z konfiguracji zaufania. `verified=true` oznacza poprawne poświadczenie również dla automatyzacji, usługi lub obserwatora; nie jest samoistną klasyfikacją AI. Niezweryfikowana deklaracja `attributes.actor_kind="ai"` nie zastępuje tej kontroli. HMAC pozostaje mechanizmem współdzielonego sekretu: posiadacz klucza może wytworzyć poprawne poświadczenie, więc wiarygodność instrumentacji i ochrona kluczy należą do założeń systemu. [Poświadczenia producentów](../../ai_observatory/provenance.py).

Istnieje też osobna granica pomiędzy zdarzeniem zewnętrznym a metadanymi magazynu. Publiczna ścieżka dopisywania nadaje pochodzenie `external`. Wpisanie przez nadawcę nazwy `aioc.meta`, pola `_origin` lub wyglądającego oficjalnie pokwitowania nie daje uprawnień do utworzenia `internal_metadata`. Wewnętrzne wpisy powstają podczas określonych operacji magazynu i dokumentują między innymi powiązanie importu SBOM albo zapisanego przypadku analitycznego. Uczestniczą w łańcuchu, lecz nie są obserwacjami działania analizowanej aplikacji. [Rozdzielenie pochodzenia](../../ai_observatory/store.py), [zakres analizy](../../ai_observatory/analyst.py).

Analiza otrzymuje granicę `snapshot_last_seq`: najwyższy numer zdarzenia dopuszczony do jej przebiegu. Kolejne odczyty zachowują tę granicę i filtry zakresu. Późniejsze zdarzenia nie zmieniają po cichu podstawy wcześniejszego wnioskowania. Również inwentarz komponentów jest wybierany spośród importów dostępnych przed tą granicą. Jest to spójność względem kolejności przyjęcia; nie dowodzi, że wszystkie rzeczywiste działania nastąpiły w tej samej kolejności ani że żaden log nie dotarł później. [Migawka analizy](../../ai_observatory/analyst.py), [wersjonowanie inwentarza](../../ai_observatory/store.py).

Checkpoint uwierzytelnia tożsamość magazynu, ostatni numer i końcowy skrót. Zachowany niezależnie od modyfikowanej bazy umożliwia kontrolę, czy nie usunięto jej końcowego fragmentu. Sam poprawny łańcuch nie wystarcza do wykazania braku takiego skrócenia; nie chroni też przed administratorem dysponującym wszystkimi właściwymi kluczami i kopiami kontrolnymi. [Checkpoint i kontrola integralności](../../ai_observatory/store.py).

## 3. Marker proxy: obserwacja wejścia, wyboru trasy i odpowiedzi

Proxy działa na interfejsie loopback i kieruje ruch do jawnie skonfigurowanych lokalnych backendów HTTP. Polityka `round_robin` albo `trace_hash` wybiera cel z tej listy. Nie odkrywa usług i nie wykonuje dodatkowych prób aplikacyjnych. Istotna obserwacja powstaje na granicy routingu: można zapisać, jaki backend wybrano dla konkretnego żądania, zamiast odgadywać go z późniejszego tekstu odpowiedzi. Identyfikator backendu reprezentuje skonfigurowany adres; nie jest pomiarem binarnego pliku, uruchomionego modelu ani jego wersji. [Implementacja proxy](../../ai_observatory/proxy.py), [zakres markerów](../../docs/MARKERS.md).

Na wejściu proxy usuwa dostarczone przez klienta nagłówki znaczników i korelacji, następnie tworzy własny identyfikator śladu. Klient otrzymuje w tej warstwie nazwę `unattributed-client`. Nawet przekazanie nagłówka sugerującego tożsamość AI nie podnosi jego wiarygodności. Znacznik wiąże ślad, wystawcę, wybrany backend, kohortę oraz okres ważności poprzez HMAC. Jest czytelny, niezaszyfrowany i nie stanowi uprawnienia dostępu. [Filtrowanie nagłówków](../../ai_observatory/proxy.py), [kodowanie znacznika](../../ai_observatory/markers.py).

Trzeba precyzyjnie rozróżnić etapy od typów zdarzeń. **Ingress oznacza walidację i oczyszczenie wejścia; obecny kod nie emituje osobnego `http.ingress`.** Zapisuje `http.route` przed przekazaniem żądania, `http.response` po odebraniu odpowiedzi backendu oraz `http.error` przy odpowiednich odmowach i błędach. Odpowiedź wskazuje zdarzenie wyboru trasy przez `parent_id`. Jej status `received` oznacza odebranie przez proxy, bez gwarancji, że klient przeczytał całą odpowiedź. [Zdarzenia HTTP i ich znaczenie](../../docs/MARKERS.md).

```mermaid
sequenceDiagram
  participant C as Klient lub instrumentowany agent
  participant P as Proxy obserwatora
  participant S as Store
  participant B as Lokalny backend
  C->>P: Żądanie z niezweryfikowanymi nagłówkami
  Note over C,P: Granica zaufania: proxy nadaje własny ślad i marker
  P->>S: Poświadczone http.route
  alt Zapis przyjęty
    P->>B: Żądanie z nadanym śladem
    B-->>P: Odpowiedź
    P->>S: Poświadczone http.response
    P-->>C: Odpowiedź oraz własny marker
    opt Klient ma odrębną instrumentację i klucz
      C->>S: Poświadczone agent.action z tym śladem
    end
  else Nie można utrwalić wyboru trasy
    P-->>C: 503 bez przekazania do backendu
  end
```

Nieudany zapis wyboru trasy zatrzymuje przekazanie żądania. Jeżeli zapis zawiedzie już po kontakcie z backendem, rośnie licznik `event_sink_errors`; proxy nie ponawia wykonania i nie może cofnąć skutków wcześniejszego żądania. Dane obserwacyjne nie zawierają surowych ciał ani tokenu znacznika. Skrót celu żądania umożliwia ograniczone porównania, lecz nadal może ujawniać wartości o małej liczbie możliwych wariantów. [Obsługa awarii i zakres danych](../../ai_observatory/proxy.py), [widoczność operacyjna](../../docs/MARKERS.md).

Dopiero osobne, poprawne poświadczenie `agent.action` może dostarczyć wiarygodnej deklaracji rodzaju wykonawcy. Wspólny ślad łączy obserwacje, ale nie uwierzytelnia klienta i nie dowodzi samodzielnie związku przyczynowego. To rozdzielenie zapobiega traktowaniu samego znacznika proxy jako dowodu działalności AI. [Granice korelacji](../../docs/MARKERS.md), [weryfikacja wykonawcy](../../ai_observatory/provenance.py).

## 4. SBOM, pokwitowania i przykład powstawania kontekstu

Import SBOM dostarcza deklarowanego inwentarza komponentów i zależności. Implementacja obsługuje określony podzbiór komponentów oraz zależności CycloneDX JSON 1.4–1.7 i SPDX 2.3 JSON. Zachowuje między innymi identyfikatory, wersje, dostępne skróty i wybrane odwołania. Raportuje nierozwiązane referencje oraz ograniczenia importu. Zagnieżdżenie komponentów nie staje się automatycznie zależnością, a nieobsługiwane części standardu nie są przedstawiane jako sprawdzone. [Importer SBOM](../../ai_observatory/store.py).

Taki graf nadaje obserwacjom kontekst: można porównać widoczne komponenty i przejścia z deklaracją dostawcy. Rozbieżność wskazuje problem wymagający wyjaśnienia. Sama zgodność nazw i deklarowanych skrótów nie dowodzi jednak, że właśnie ten plik wykonywalny działał w pamięci, że zależności są kompletne ani że komponent jest bezpieczny. Odczyt deklaracji nie zastępuje pomiaru środowiska wykonawczego. [Znaczenie inwentarza](../../docs/ARCHITECTURE.md), [przechowywane pola SBOM](../../ai_observatory/store.py).

Import i zapis przypadku analitycznego otrzymują pokwitowania `chain_receipt`. Magazyn wylicza skrót kanonicznego artefaktu bez samego pokwitowania, aby uniknąć cyklicznej definicji skrótu. Następnie wiąże identyfikator, rodzaj i skrót z wewnętrznym wpisem łańcucha. Zapis artefaktu i wpisu odbywa się w jednej transakcji. Powstaje metałańcuch dokumentujący, który inwentarz lub wynik związano z historią magazynu. Sprawdza on trwałość powiązania, a nie poprawność rozumowania zawartego w raporcie. [Powiązanie artefaktów](../../ai_observatory/store.py).

**Poniższy przebieg jest wyłącznie syntetycznym przykładem objaśniającym. Nie przedstawia danych pomiarowych, rzeczywistych identyfikatorów ani wyniku kwalifikacji.** Przyjmijmy deklarację komponentów `load-balancer` i `worker-A`, skonfigurowanego obserwatora oraz odrębnie skonfigurowanego wykonawcę AI.

| Krok | Przykładowy wpis | Co wnosi do dostępnych obserwacji |
| --- | --- | --- |
| 1 | `aioc.meta.sbom_import` | Wiąże wersję deklarowanego inwentarza ze skrótem i kolejnością magazynu. |
| 2 | `service.observation` bez poświadczenia | Utrwala komunikat o działaniu usługi; deklaracja rodzaju aktora pozostaje niezweryfikowana. |
| 3 | `http.route`, ślad `T` | Obserwator poświadcza wybór skonfigurowanego backendu. |
| 4 | `http.response`, ślad `T` | Obserwator poświadcza odebranie odpowiedzi, wskazując wpis wyboru trasy. |
| 5 | `agent.action`, ślad `T` | Wykonawca poświadcza własne zdarzenie; poprawność jego poświadczenia jest sprawdzana osobno. |
| 6 | `aioc.meta.case_publication` | Wiąże zapisany przypadek analityczny z konkretną treścią artefaktu. |

Po kroku 5 analiza może zamrozić zakres. Widzi wtedy deklarowany inwentarz, obserwację trasy, odpowiedź i odrębnie uwierzytelnione działanie. Komunikat z kroku 2 nadal nie uzyskuje automatycznie pochodzenia AI. Pokwitowanie z kroku 6 utrwala wynik opracowania; nie dodaje dowodu o zachowaniu wykonawcy. [Zakres i pochodzenie analizy](../../ai_observatory/analyst.py), [obsługa metadanych](../../ai_observatory/store.py).

W tym miejscu powstaje podstawa przewagi informacyjnej: system dysponuje rozróżnieniami pochodzącymi z jawnie instrumentowanych granic, których może brakować w zwykłym komunikacie tekstowym. Nie tworzy ich większa pewność językowa modelu. Jeżeli usuniemy poświadczenie wykonawcy, obserwację trasy albo właściwą wersję inwentarza, zakres uzasadnionych wniosków powinien się odpowiednio zmniejszyć. Formalne warunki porównania zakresów obserwacji opisuje [uzasadnienie przewagi strukturalnej](../../docs/STRUCTURAL_ADVANTAGE.md).

## 5. Ramy semantyczne i cyklometr relacji

Warstwa percepcji porządkuje już pozyskane zdarzenia, aby ograniczyć powtarzanie ich szczegółów w kontekście modelu. Pełne rekordy nadal przechodzą analizę deterministyczną. Każde zdarzenie zostaje odczytane, otrzymuje własny wynik weryfikacji pochodzenia i zachowuje tożsamość. Oszczędność dotyczy reprezentacji przekazywanej do modelu, a nie pominięcia odczytu całych zdarzeń. Ten podział jest zapisany bezpośrednio w [perception.py](../../ai_observatory/perception.py).

Rama semantyczna nie jest swobodnym streszczeniem napisanym przez AI. Powstaje z określonych pól rekordu, wyniku weryfikacji proweniencji oraz opisu relacji z wcześniejszymi zdarzeniami. Osobno pozostają pola właściwe pojedynczemu wystąpieniu: identyfikator, czas, numer sekwencji, skrót łańcucha, czas przyjęcia, oznaczenie duplikatu i poświadczenie. Są to dane potrzebne do dokładnej rekonstrukcji, nazywane w kodzie `residual`.

Relacyjna część ramy obejmuje między innymi odstęp od poprzedniego zdarzenia, skrót jego treści semantycznej, układ ról ostatnich komponentów oraz informację, czy wskazany rodzic był już widoczny. Uwzględnia również treść i odstęp czasowy rodzica. Identycznie wyglądające komunikaty z różnymi odstępami, rodzicami lub stanami weryfikacji mogą więc tworzyć różne ramy. Dopasowanie wymaga równości rzeczywistych bajtów kanonicznej reprezentacji. Sama zgodność skrótów nie upoważnia do ograniczenia szczegółów.

Historia predyktora jest oddzielona dla dokładnej trójki `actor_id`, `session_id`, `trace_id`. Podobieństwo nazw nie scala podmiotów ani śladów. To istotna różnica względem motywów wyznaczanych przez [cyclometer.py](../../ai_observatory/cyclometer.py): cyklometr potrafi opisać kształt przejścia przez komponenty za pomocą ról, takich jak pierwszy komponent, drugi komponent i powrót do pierwszego. Zachowuje jednak identyfikatory zdarzeń stanowiących podstawę obserwacji.

Cyklometr sprawdza między innymi brakujących rodziców, konflikty śladów rodzica i dziecka, niejednoznaczność czasową, cykle deklarowanego pochodzenia oraz powtarzalne motywy długości dwóch, trzech i czterech zdarzeń. Wspólny motyw wskazuje podobieństwo przebiegu, nie autorstwo AI. Deklarowana relacja rodzic–dziecko również nie staje się przez sam zapis niezależnie udowodnioną przyczynowością.

Szczególne znaczenie ma ochrona dowodów stojących za ustaleniami dotyczącymi bezpieczeństwa. Lista prezentowanych cytowań może mieć limit długości, ale wewnętrzny zbiór `protected_evidence_ids` zachowuje wszystkich uczestników takich ustaleń. Ograniczenie widoku raportu nie może pośrednio ukryć ich przed mechanizmem ochrony kontekstu.

## 6. Prognoza przed aktualizacją i sprawdzalna rekonstrukcja

Predyktor korzysta z dwóch poprzednich ram w danej historii. Przewiduje kolejną ramę dopiero wtedy, gdy odpowiadające przejście wystąpiło wcześniej co najmniej dwa razy, a najczęstszy kandydat ma jednoznaczną przewagę. Przy niewystarczającym wsparciu powstrzymuje się od prognozy. Historię buduje od początku przekazanego zestawu; krótki fragment bez odpowiedniego wcześniejszego kontekstu nie dziedziczy gotowej prognozy z wyobrażonej przeszłości.

Kolejność ma znaczenie: prognoza zostaje utrwalona przed wyliczeniem ramy bieżącego zdarzenia. Następnie kod odczytuje jego rzeczywistą treść, sprawdza poświadczenie, wyznacza ramę i zapisuje trafienie albo rozbieżność. Dopiero wtedy aktualizuje liczniki przejść. Bieżące zdarzenie nie może dostarczyć dowodu na własną wcześniejszą przewidywalność.

```mermaid
flowchart TD
    H[Historia poprzednich ram] --> S{"Wystarczające wsparcie i przewaga?"}
    S -->|Tak| P[Utrwal prognozę]
    S -->|Nie| A[Utrwal brak prognozy]
    P --> V[Sprawdź bieżące zdarzenie i ramę]
    A --> V
    V --> R[Zapisz trafienie oraz nowość]
    R --> U[Zaktualizuj historię]
    U --> H
```

Trafna prognoza jest tylko jednym warunkiem ograniczenia powtarzalnych szczegółów. Pełny wiersz zachowują nowe i nieoczekiwane ramy, nowo pozyskane obserwacje, wskazani rodzice, graniczne wystąpienia ram oraz dowody objęte ochroną. Zachowywane są także nieprawidłowo poświadczone rekordy, rozbieżności czasu i brakujące identyfikatory korelacji. Obecne, ale niezweryfikowane poświadczenie stanowi bezpośrednią przeszkodę; brak wiarygodnej proweniencji jest również oceniany przez analizę relacji. Mechanizm nie usuwa problematycznej informacji dlatego, że powtarza się często.

**Ilustracja syntetyczna: `P P P N`.** To fragment dłuższej historii po okresie uczenia przejść, nie wynik pomiaru. Załóżmy, że trzy `P` mają identyczne ramy, wcześniejszy reprezentant znajduje się przed fragmentem, a pierwsze dwa pokazane wystąpienia nie są chronionymi cytowaniami ani rodzicami. `N` zmienia atrybut fazy operacji. Ostatnie `P` jest ostatnim wystąpieniem tej ramy w analizowanym oknie.

| Wystąpienie | Co sprawdza kod | Możliwa reprezentacja w kontekście |
| --- | --- | --- |
| Pierwsze `P` | Pełny rekord, poświadczenie, zgodność ramy i prognozy | Odwołanie do reprezentanta oraz własne ID, sekwencja i czas |
| Drugie `P` | Te same kontrole, wykonane dla tego wystąpienia | Kolejne odwołanie z własnymi danymi wystąpienia |
| Trzecie `P` | Te same kontrole oraz pozycja graniczna | Pełny wiersz jako ostatnie wystąpienie ramy |
| `N` | Rzeczywista zmiana atrybutu i powstanie nowej ramy | Pełny wiersz z nową treścią |

Jeżeli `P P P N` stanowi całe wejście, nie wolno zakładać powyższej redukcji: może zabraknąć wsparcia predykcji, a zabezpieczenia zachowają wiersze. Nawet przy spełnionych warunkach kod wybiera pełny kontekst, gdy zapis skrócony nie jest mniejszy. `N` nie oznacza ataku; oznacza nowość względem poznanych ram. Mechanizm nie przewiduje intencji, przyszłych ataków ani działań, których nie zarejestrowano.

Certyfikacja obejmuje dwa sprawdzenia. Wewnętrzny dekoder odtwarza wszystkie wejściowe pola z ram i danych pojedynczych wystąpień, po czym porównuje pełne bajty kanoniczne. Oddzielny dekoder sprawdza odtwarzalność projekcji przeznaczonej dla modelu. Kontekst używa `event_columns` i `event_rows`, wspólnych `provenance_profiles` oraz rejestru `repetition_groups`. Wystąpienie dziedziczy pola reprezentanta, zachowując własne ID, sekwencję i czas.

Sam tekst wejścia modelu nie zawiera wszystkich surowych poświadczeń. Pełna rekonstrukcja wymaga zachowanych danych źródłowych; pokwitowanie wskazuje referencje i skróty. Wiąże również wynik deterministyczny przez `authority_sha256`. Równość rekonstrukcji nie jest certyfikatem identycznych odpowiedzi językowych. Gdy rekonstrukcja jest niepoprawna, wywołanie zostaje niedopuszczone. Gdy brakuje oszczędności, następuje powrót do pełnego kontekstu. Jeśli wymagany kontekst przekracza budżet, kod ujawnia ograniczenie zamiast obcinać obowiązkowe dowody.

## 7. Aktywne pozyskiwanie obserwacji w zamrożonym zakresie

[Analityk](../../ai_observatory/analyst.py) może poprosić o dodatkowe dane, ale operuje wewnątrz granic ustalonych przed analizą. Początkowy checkpoint wyznacza `snapshot_last_seq`. Filtry operatora, sufit sekwencji i odpowiadający mu import deklaracji komponentów pozostają związane z daną sprawą. Zdarzenie dopisane później nie staje się automatycznie częścią bieżącego materiału.

Katalog obejmuje cztery odczyty: `trace_context`, `session_context`, `actor_history` i `component_activity`. Każdy wymaga zakotwiczenia w już pozyskanym `event_id`. Wartość śladu, sesji, aktora albo komponentu pochodzi z tego rekordu. Model proponuje wybór, a kod sprawdza jego dopuszczalność. Żądanie nie jest wykonywalnym SQL, poleceniem systemowym ani dowolnym adresem do odczytu.

Dodatkowe filtry mogą wyłącznie zawężać zakres operatora. Wartości identyfikacyjne muszą już występować w dowodach; granice czasu podlegają kontroli. Kierunek `after` zaczyna za największą sekwencją aktualnie obserwowanego dopasowania. Kierunek `before` pobiera ograniczoną wcześniejszą część historii w rosnącej kolejności sekwencji; nie oznacza dowolnego przeszukiwania magazynu.

Kod dopuszcza najwyżej dwie rundy dodatkowych obserwacji, trzy propozycje w rundzie i sto wierszy w jednym dodatkowym odczycie. Początkowa strona może zawierać do pięciuset wierszy. Łączny budżet wszystkich odczytów, obejmujący także stronę początkową, nie przekracza pięciuset wierszy. Do zużycia zaliczają się również rekordy początkowe, duplikaty oraz wiersze odrzucone przez granicę snapshotu. Wewnętrzne pokwitowania magazynu nie są zdarzeniami obserwowanego działania, ale również zużywają budżet odczytu. Limity nie znikają, gdy zapytanie nie przynosi użytecznej informacji.

Po pozyskaniu nowych zdarzeń następuje ponowna analiza relacji i przygotowanie kontekstu. Nowe identyfikatory otrzymują ochronę pełnych szczegółów. Pętla kończy się między innymi przy braku nowych danych, pustej propozycji, wyczerpaniu budżetu lub niedostępności modelu. Sygnał, że początkowa strona mogła być niepełna, jest wskazówką do wyboru odczytu; nie dowodzi istnienia dalszych pasujących zdarzeń. Zakres, odmowy, wykonane zapytania i nowe dowody pozostają w zapisie sprawy.

## 8. Jawna mapa proweniencji r4 i granice interpretacji

Końcowe zadanie śledzenia otrzymuje `tracking_focus_event_ids`. Jeśli analiza pozyskała nowe zdarzenia, lista wskazuje właśnie je. Gdy nowych danych nie ma, preferowane są dostępne zdarzenia typu `agent.action`; w ich braku lista obejmuje pozyskane rekordy. Wybór wynika z sposobu pozyskania i typu zdarzenia. Nie korzysta z ukrytej odpowiedzi oceniającej eksperyment.

Doprecyzowanie r4 dodaje `tracking_provenance_by_event_id`. Mapa jest wyprowadzana z końcowego kontekstu przez jego dekoder, dla identyfikatorów objętych skupieniem uwagi. Udostępnia jawnie dwie wartości: `provenance` i `verified`. Nie wprowadza nowego źródła wiedzy ani nie zastępuje walidatora. Ułatwia prawidłowe odczytanie informacji wcześniej przedstawionej jako indeks profilu. Brak wskazanego zdarzenia w dekodowanym kontekście powoduje odmowę.

Rozróżnienie jest konkretne: `verified=true` oznacza poprawne skonfigurowane poświadczenie danego rodzaju podmiotu, także automatyzacji. Nie oznacza samoistnie AI. Nazwa producenta, tekst w `attributes.actor_kind` i ogólna atrybucja sprawy nie zastępują wyniku weryfikacji pojedynczego zdarzenia. Niezaufane profile pozostają `unknown` z `verified=false`, również przy deklarowanym autorstwie AI.

[Schemat odpowiedzi](../../ai_observatory/response_schema.py) wymaga jednej obserwacji, jednego cytowanego identyfikatora, jednej strukturalnej decyzji śledzenia i jednego ograniczenia. Jego pola i dopuszczalne typy są stałe; nie zawierają odpowiedzi wzorcowych. Ograniczenie generacji do JSON pomaga zachować formę, lecz nie dowodzi poprawności treści. Po otrzymaniu odpowiedzi działa odrębna walidacja. Dokładna liczność elementów jest wymaganiem schematu wysyłanego do serwera generacji. Lokalny walidator niezależnie sprawdza dowody, atrybucję i przekazane krotki, ale nie odtwarza wszystkich ograniczeń liczności tego schematu. Sam zapis żądania `strict=true` nie jest dowodem jego egzekwowania przez dowolny backend.

Krotka śledzenia zawiera dokładnie `event_id`, `actor_id`, `component_id`, `trace_id`, `provenance` i logiczne `verified`. [Walidator śledzenia](../../ai_observatory/tracking.py) wymaga zgodności pól z jednym pozyskanym i rzeczywiście cytowanym rekordem. Sam ponownie oblicza wynik weryfikacji producenta. Nie przyjmuje mapy werdyktów dostarczonej przez model. Numer `_seq` nie może zastąpić identyfikatora zdarzenia. Brakujące lub dodatkowe pola, niepoprawny typ, duplikat, obce cytowanie albo sprzeczność powodują odrzucenie całego zestawu decyzji.

To weryfikacja typowanych faktów o dowodzie, nie pełna ocena rozumienia sytuacji. Poprawna krotka dotycząca starego zdarzenia może nadal nie spełniać wymogu wykazania użycia nowo pozyskanej obserwacji. Dopiero odrębne punktowanie określa wymagany podzbiór dowodów. Proza modelu pozostaje interpretacją; jej poprawnie brzmiący fragment nie zastępuje krotki i nie otrzymuje jej uprawnień dowodowych.

Pole atrybucji odpowiedzi musi być zgodne z wynikiem deterministycznym. Dodatkowy strażnik językowy odrzuca rozpoznane deklaracje zweryfikowanej aktywności AI bez właściwych cytowań. Jest to ograniczona kontrola wybranych sformułowań, a nie pełna weryfikacja znaczenia prozy. Ani płynna narracja, ani certyfikat reprezentacji nie ustanawiają prawdy o ukrytych działaniach. Szczegółowy zakres gwarancji opisuje [dokument o przewadze warunkowej](../../docs/STRUCTURAL_ADVANTAGE.md); sposób odczytu ograniczeń i pokwitowań — [instrukcja obsługi](../../docs/OPERATIONS.md).

## 9. Przewaga informacyjna i nierozróżnialne wykonania

Warunkowa przewaga systemu zaczyna się od pytania, co obserwator może zobaczyć. Kanał O0 oznacza zwykły zapis o dokładnie określonych polach. Kanał O1 udostępnia dodatkowe, uwierzytelnione obserwacje tras, relacji i pochodzenia oraz deklarowany kontekst komponentów. Kanał O2 reprezentuje kompletny konwencjonalny tracing z równoważną informacją i założeniami zaufania. Ograniczony O0 może pozostawić różne wykonania nierozróżnialne. Wykazanie tej sytuacji wymaga wskazania konkretnego pytania, na które ich wspólny zapis nie pozwala odpowiedzieć jednoznacznie.

Rozważmy **syntetyczny przykład A/B**, służący wyłącznie wyjaśnieniu zasady. W świecie A żądanie `req-17` trafia do `backend-a`, a w świecie B do `backend-b`. W obu światach zwykły log zawiera tę samą godzinę, metodę `POST`, ścieżkę `/owned/check`, identyfikator żądania, status `200` i długość odpowiedzi równą 32 bajtom. Pozostałe interesujące nas właściwości pozostają jednakowe. Pytanie brzmi: który backend faktycznie wybrano? Sam opisany log nie zawiera odpowiedzi. Oba światy pasują do niego równie dobrze, jeżeli nie dostarczymy dodatkowych założeń lub obserwacji.

Formalnie mamy `O0(A) = O0(B)`, lecz `q(A) ≠ q(B)`, gdzie `q` oznacza wybraną trasę. Każda jednoznaczna odpowiedź wyliczona wyłącznie z tego samego wejścia będzie taka sama dla A i B, więc nie może być poprawna w obu światach. Większa moc obliczeniowa nie usuwa tej niejednoznaczności. Losowanie albo założenia o częstości tras mogą prowadzić do zgadywania, ale nie do pewnego rozstrzygnięcia każdego wykonania. Argument dotyczy także idealnego analityka ograniczonego do O0.

Pośrednik obserwujący rzeczywisty wybór trasy może dodać brakujący pomiar. Jeżeli poświadczenie jest prawidłowe, a instrumentacja i granice obserwacji odpowiadają przyjętym założeniom, O1 odróżnia A od B. Poniższy diagram pokazuje rozdzielenie jednej klasy nierozróżnialności przez dodatkową obserwację. Strzałka z pomiaru jest istotna: rozdzielenie nie powstaje przez samą zmianę etykiety wcześniejszego logu.

```mermaid
flowchart TD
    O["O0: jedna klasa {A, B}"] --> S["O1: uwzględnienie dodatkowej obserwacji"]
    M["Uwierzytelniony pomiar rzeczywistej trasy"] --> S
    S --> A["Klasa {A}: backend-a"]
    S --> B["Klasa {B}: backend-b"]
```

Właśnie w tym sensie obserwator korzystający z O1 może mieć przewagę nad silniejszym obliczeniowo obserwatorem O0. Jest to przewaga dostępu do informacji, warunkowa względem zaufania i pokrycia obserwacyjnego. O2, zawierający te same istotne informacje, odzyskuje te same odpowiedzi. Nie wykazano informacyjnej wyższości nad równie kompletnym tracingiem. Metawskaźnik wyliczony wyłącznie z O0 może ułatwiać wyszukiwanie i korelację, lecz nie ujawni brakującej trasy. Szczegóły kanałów i założeń określa [opis dowodu strukturalnego](../../docs/STRUCTURAL_ADVANTAGE.md).

## 10. Te same dowody, mniejszy kontekst i dokładny zakres pomiaru

Drugi rodzaj korzyści dotyczy organizacji już posiadanej informacji. System zachowuje pozyskane, znormalizowane zdarzenia w magazynie, sprawdza ich pochodzenie i analizuje relacje. Powtarzalny szczegół może krócej przedstawić modelowi, gdy predykcja oparta na przeszłości zostanie potwierdzona porównaniem aktualnych danych i zachowane zostaną wymagane dowody. Predykcja nie zastępuje odczytu bieżącego zdarzenia. Zakres odtwarzalności obejmuje zadeklarowane operacje i dane związane z magazynem; nie jest gwarancją identyczności dowolnych wypowiedzi modelu.

Formalne porównanie v2 objęło trzy pary. W każdej zachowano ten sam zakres źródeł, kolejność i granicę sekwencji, inwentarz komponentów, konfigurację zaufania, model oraz parametry generowania. Kolejność wariantów ustalono przed wywołaniami i zmieniano między przypadkami. Miarą były rzeczywiste `prompt_tokens` zgłoszone przez serwer, wraz z instrukcjami i dodatkowymi polami prezentacji. Pełny kontekst i kontekst predykcyjny otrzymały identyczny interfejs zadania.

| Przypadek | Pełny kontekst | Kontekst predykcyjny | Poprawne punktowane decyzje: pełny / predykcyjny |
| --- | ---: | ---: | ---: |
| Uwierzytelnione działania AI | 6871 | 5549 | 1 / 1 |
| Uwierzytelniona automatyzacja | 6078 | 4758 | 1 / 1 |
| Niezweryfikowane deklaracje AI | 5661 | 4352 | 1 / 1 |
| Łącznie | 18 610 | 14 659 | 3 / 3 |

Redukcja wynosi `(18 610 − 14 659) / 18 610`, czyli w zaokrągleniu **21,230521%**. Mianownikiem jest suma wejścia pełnego kontekstu w trzech parach. Próg 20% dotyczy agregatu: pierwsza para osobno osiąga 19,2403%. Każde z sześciu ramion przedstawiło jedną poprawną, cytowaną krotkę dotyczącą wymaganego zdarzenia. W przypadku AI wybrano różne poprawne zdarzenia. Ocena nie wymagała identycznej wypowiedzi ani identycznego wyboru zdarzenia.

W ramionach porównania nie wykonywano dodatkowych odczytów. Osobna aktywna analiza pozyskała trzy nowe zdarzenia i poprawnie wykorzystała jedno z nich w punktowanej decyzji. Cały formalny przebieg obejmował 13 wywołań: cztery obserwowanego modelu, trzy aktywnej analizy i sześć ocen porównawczych. Zużył 45 091 tokenów wejściowych oraz 2961 wyjściowych, razem 48 052. Wszystkie pokwitowania miały pomiar użycia; nie było ponowień. Redukcja 21,23% nie opisuje oszczędności całego przebiegu, rozwoju, energii ani czasu pracy.

Silne punkty odniesienia pozostają konieczne. Oprócz pełnego kontekstu ujawniono zwykłą deduplikację dokładnych ramek i wariant grupowania powtórzeń. Nie wykazano przewagi predyktora nad taką bezpieczną kompresją; same porównania bajtów reprezentacji nie są porównaniem kosztu wszystkich wywołań modeli. W kontroli nowości zachowano 16/16 zdarzeń, a przy naturalnej zmienności rzeczywistych działań 12/12. W obu przypadkach redukcja rozmiaru serializowanego kontekstu w bajtach wyniosła 0%; te kontrole nie obejmowały osobnego pomiaru tokenów wywołań modelu. To prawidłowe zachowanie, gdy brak potwierdzonej redundancji. Dane i ograniczenia zawierają [wynik v2](current/public-summary.json) oraz [opis percepcji](../../docs/PERCEPTION.md).

## 11. Podział pracy między model i warstwę deterministyczną

Określenie „słabszy model” wyraża kierunek badań nad obroną korzystającą z dostępnej struktury. W tej kwalifikacji występują rzeczywisty model obserwowany i lokalny Bielik jako analityk, lecz nie przeprowadzono niezależnego rankingu ich zdolności w zadaniu obronnym. Liczba parametrów ani rola przypisana w eksperymencie nie dowodzi takiego rankingu. Obecny wynik pozwala ocenić konkretny sposób pracy analityka z dowodami i jego koszt.

Warstwa deterministyczna odpowiada za normalizację, zakres pozyskania danych, weryfikację skonfigurowanych poświadczeń, analizę relacji i kontrolę prezentacji kontekstu. Sprawdza też końcową krotkę: identyfikator zdarzenia, aktora, komponent, ślad, pochodzenie i stan weryfikacji. Niepoprawny element powoduje odrzucenie całego zgłoszonego zestawu. Kontekst SBOM pozostaje deklaracją komponentów; powiązanie zapisu z historią magazynu nie dowodzi rzeczywistego uruchomienia pliku ani przyczynowości.

Model proponuje odczyty z dozwolonego katalogu i tworzy cytowaną ocenę. Zakres uwagi jest jawny: nowe obserwacje, przy ich braku pozyskane akcje, a gdy i tych brak, dostępne zdarzenia. Mapa proweniencji odkodowuje dwa pola już obecne w kontekście. Model korzysta więc z wyników systemowej weryfikacji; nie ustala samodzielnie autorstwa bez instrumentacji i nie weryfikuje HMAC własnym rozumowaniem. Pozostałe wartości odczytuje z wybranego zdarzenia, a oddzielny walidator ponownie sprawdza całość.

Taki podział może ułatwić pracę modelowi o ograniczonych zasobach, ponieważ dostaje on uporządkowane zadanie, wyraźne reguły i możliwość pozyskania brakującego fragmentu śladu. Rzeczywisty udział LLM wymaga dalszych porównań z dobrym rozwiązaniem deterministycznym otrzymującym te same dane. Poprawna pojedyncza krotka nie oznacza poprawnego zrozumienia wszystkich zdarzeń ani nieomylności swobodnego uzasadnienia. Zakres punktowania opisuje [zamrożony protokół](../../PRODUCT_RELEASE_GATES.json).

## 12. Dojrzałość wyniku i następne pytania badawcze

Wersja 0.1.1 przeszła 17 wymaganych bramek i 11 kontroli działania. Zestaw Linux zaliczył 106 testów. Windows uruchomił 106 testów, z których 105 zaliczono, a jeden dotyczący POSIX prawidłowo pominięto. To dowody działania mechanizmów w sprawdzonych warunkach. Publiczny wynik zachowuje pokwitowania i skróty, lecz pełny audyt surowych przebiegów wymaga także prywatnych oryginałów.

Należy rozdzielić dwie liczebności. Dowód strukturalny obejmuje 1728 wykonań skończonego modelu z horyzontem czterech żądań. Natywne porównanie kontekstów obejmuje natomiast 70 rekordów kontrolowanego środowiska, rozdzielonych na przypadki 24, 24 i 22. Zawierają one rzeczywiście wykonane działania oraz celowo powtarzalne obserwacje usług. Nie są 70 niezależnymi incydentami terenowymi. Rozłączność pełnych wykonań horyzontów dwóch, trzech i czterech żądań nie usuwa wspólnej semantyki generatora i prefiksów. Wynik nie jest zewnętrzną replikacją.

Historia zawiera nieudaną kwalifikację v1 z 11/17 zaliczonych bramek oraz kolejne regresje na wycofanych danych. Błędy cytowań, wyboru zdarzenia i użycia proweniencji doprowadziły do doprecyzowania interfejsu przed nowym zamrożeniem. Formalny v2 użył świeżego stanu i nowych działań. Ta historia pozwala oddzielić rozwój od końcowej oceny i nie przypisywać kwalifikacji wynikom uzyskanym podczas poprawiania rozwiązania.

Następne badania powinny objąć niezależne źródła, nieznane przebiegi, utratę obserwacji i zmianę obciążenia. Potrzebne są pomiary błędów oraz odmów rozstrzygnięcia, a także porównania pełnego tracingu, bezpiecznej kompresji i analizy deterministycznej przy równoważnych informacjach. Czas należy mierzyć od zdarzenia do użytecznego ustalenia, uwzględniając kolejki, weryfikację, magazyn i model. Obecny wynik nie dowodzi działania szybszego od przeciwnika. System obserwuje i wspiera nadzór; skuteczność automatycznej prewencji pozostaje dalszym zagadnieniem. Podstawę oceny stanowią [certyfikat strukturalny](current/structural-proof.json), [log Linux](current/linux-unit-tests.txt), [log Windows](current/native-unit-tests.txt) i [jawny rejestr rozwoju](current/external-development-disclosure.json).
