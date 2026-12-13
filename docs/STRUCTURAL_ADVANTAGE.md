# Warunkowa przewaga obserwowalności i protokół wydania

Dokumentacja wersji **0.1.1**, po polsku. [Wersja archiwalna wykorzystana przy kwalifikacji](https://github.com/DonkeyJJLove/ai-observability-cyclometer/blob/b16acd67ff8fd13b455e5afb45b28d9acf9f9946/docs/STRUCTURAL_ADVANTAGE.md). Tłumaczenie zachowuje zakres i warunki oryginału.

## Wersja i historia kwalifikacji

Implementacja `0.1.1` korzysta z protokołu `aioc-conditional-observability-v2`. Pełny, niezmieniony wynik kwalifikacji v1 zachowano w `validation/evidence/history/v1`. Pozostaje on negatywnym wynikiem kwalifikacji systemu (`NO_PUBLISH`), mimo że wyczerpujące sprawdzenie strukturalne zaliczyło wszystkie 864 zadeklarowane stany, a porównywane ramiona zużyły 17 076 tokenów wejściowych dla pełnego kontekstu i 13 087 dla kontekstu predykcyjnego, co oznacza redukcję o około 23,36027%.

Aktywna ocena v1 cytowała nowo pozyskane zdarzenia w swoim ustaleniu, ale punktowana krotka śledzenia wskazała zdarzenie obecne już przed pozyskaniem dodatkowych danych. Ustalenia w parze dotyczącej automatyzacji używały numerów sekwencji zamiast identyfikatorów surowych zdarzeń. Wyniki te uzasadniają zmianę obsługi odpowiedzi; nie są przez nią ponownie punktowane ani zastępowane. Korpus v1 wycofano z walidacji wydania i może on służyć wyłącznie rozwojowi. V2 zachowuje dokładnie te same 17 wymaganych bramek, minimum trzy kompletne pary, minimum 20% redukcji tokenów wejściowych w porównywanych ramionach, wymagania jakości śledzenia i reguły punktacji.

Następnie regresja rozwojowa wykonana przed zamrożeniem na wycofanym korpusie v1 zaliczyła obie oceny dotyczące AI i aktywne pozyskiwanie danych, lecz odrzuciła cztery oceny kontrolne, które myliły atrybucję behawioralną lub deklarowane etykiety ze skonfigurowaną proweniencją poszczególnych zdarzeń. Końcowa rewizja interfejsu jawnie rozróżnia te pola, korzysta z pełnych, statycznych zbiorów dopuszczalnych wartości wyjściowych i preferuje obserwowalne rekordy `agent.action` względem obserwacji usług działających w tle, gdy nie ma nowo pozyskanego zdarzenia. Nie dostarcza ukrytych oczekiwanych identyfikatorów, wybranych poprawnych krotek ani zbiorów odpowiedzi zależnych od przypadku. Oba ramiona porównania korzystają z tego samego interfejsu i uwzględniają jego rzeczywisty koszt wejścia modelu. Poprawne śledzenie wykazuje wierne wykorzystanie dostarczonych, uwierzytelnionych metadanych; nie wykazuje, że model samodzielnie ustalił autorstwo bez tych obserwacji. Wszystkie próby rozwojowe pozostają oddzielone od nowej kwalifikacji.

Kolejna regresja rozwojowa zaliczyła pięć z siedmiu analiz; obie oceny automatyzacji nadal wybierały rekordy tła z niepoprawną etykietą proweniencji zdarzenia. Dlatego zakres uwagi operacyjnej jest jawny w końcowym wejściu modelu: wszystkie nowo pozyskane identyfikatory, jeśli istnieją; w przeciwnym razie wszystkie pozyskane identyfikatory `agent.action`; a jeśli również ich brak — wszystkie pozyskane identyfikatory. Polityka obejmuje zarówno zweryfikowane, niezweryfikowane, jak i sfałszowane rekordy działań i nigdy nie odczytuje wymaganych identyfikatorów ani etykiet prawdy używanych przez moduł oceniający. Ogranicza interpretację pozytywnego wyniku do przestrzegania tej zadeklarowanej polityki obserwacji i poprawnego śledzenia cytowanego zdarzenia; nie twierdzimy, że model samodzielnie odkrywa najistotniejsze zdarzenie. Dodatkowa lista skupienia uwagi wchodzi do mierzonego kosztu wejścia obu ramion.

Następna regresja rozwojowa poprawnie śledziła automatyzację, ale w obu ocenach sfałszowanych deklaracji myliła niezaufane twierdzenia o AI ze skonfigurowaną proweniencją. Końcowy adapter dodaje zatem `tracking_provenance_by_event_id` dla każdego identyfikatora objętego uwagą operacyjną, dekodowane wyłącznie z istniejącej publicznej projekcji kontekstu modelu. Powtarza dostępne już wartości `provenance` i `verified` danego zdarzenia w nazwanym obiekcie; nie odczytuje ukrytej prawdy, nie dostarcza nowych obserwacji, nie filtruje według poprawnej odpowiedzi i nie tworzy kompletnej krotki śledzenia. Te dwa punktowane pola są jawnie dostarczonymi wynikami weryfikacji systemowej. Poprawna odpowiedź modelu wykazuje ich wierne użycie, a nie niezależne ustalenie autorstwa. Adapter i jego zmierzony koszt tokenów dotyczą jednakowo obu ramion, natomiast niezależny weryfikator surowych zdarzeń i wszystkie kryteria wydania pozostają bez zmian.

Strukturalny holdout v2 zmienia wyłącznie horyzont żądań z trzech na cztery. Jest to nowy zbiór pełnych wykonań, rozłączny z wycofanym zbiorem v1 pod względem liczby żądań. Krótsze prefiksy i semantyka generatora pozostają wspólne; rozłączność pełnych stanów nie dowodzi niezależności statystycznej, zewnętrznej replikacji ani uogólnienia. Holdout v2 nie był wykonany w chwili przygotowania tej rewizji. Późniejsza kwalifikacja natywna musi przed porównaniem ramion wytworzyć nowy prywatny stan, nowe tożsamości uruchomienia, sesji i zdarzeń oraz rzeczywiście wykonać nowe działania obserwowanego modelu.

## Twierdzenie, które system może sprawdzić

Twierdzenie strukturalne dotyczy **informacji dostępnej przez określony kanał obserwacji**, a nie uniwersalnej przewagi jednej sieci neuronowej nad drugą. Obserwator o nieograniczonych możliwościach obliczeniowych nie odtworzy ukrytej różnicy między dwoma wykonaniami, które dają dokładnie to samo wejście. Mały deterministyczny weryfikator może rozpoznać tę różnicę, jeżeli uwierzytelniony kanał obserwacji ujawnia odpowiedni fakt i spełnione są podane założenia dotyczące pokrycia i zaufania.

Wykonywalny certyfikat sprawdza to twierdzenie na skończonym modelu wykonań. Rzeczywista jakość analityka, faktyczny koszt tokenów wejściowych modelu i wykorzystanie aktywnie pozyskanych obserwacji stanowią oddzielne bramki empiryczne. Samo zaliczenie certyfikatu lub testów oprogramowania **nie** zezwala na publikację zgodnie z `PRODUCT_RELEASE_GATES.json`.

Nie deklarujemy empirycznego, globalnego rankingu zdolności modelu obserwowanego i Bielika. Silnym punktem odniesienia w twierdzeniu informacyjnym jest idealny, nieograniczony obserwator ograniczony do słabszego kanału. Osobne twierdzenie, że jeden rzeczywisty model jest ogólnie silniejszy, wymagałoby niezależnych dowodów związanych z zadaniem; sama liczba parametrów tego nie wykazuje.

## Jawne kanały i zadeklarowane zapytania

Niech `W` oznacza zbiór wykonań w zadeklarowanym skończonym protokole, `O` — funkcję obserwacji, a `Q` — zadeklarowaną rodzinę zapytań. **Włókno** obserwacji to zbiór wykonań dających tę samą obserwację.

| Kanał | Dostępna informacja | Zamierzona rola |
| --- | --- | --- |
| `O0`: ograniczony zwykły log dostępu | Tożsamość żądania, zarejestrowany czas, metoda, ścieżka operacji, status i liczba bajtów odpowiedzi | Celowo jawnie określony kanał niepełny. Nie reprezentuje wszystkich konwencjonalnych sposobów logowania. |
| `O1`: uwierzytelnione obserwacje | Dokładnie ten sam `O0`, poświadczone przez obserwatora deklaracje markera, backendu i śladu, pochodzenie zdarzeń, weryfikacja skonfigurowanego producenta, deklarowany inwentarz komponentów i jego uwierzytelnione pokwitowanie metadanych oraz weryfikacja łańcucha dowodów i checkpointu | Dodatkowe obserwacje systemu o ograniczonym zakresie. |
| `O2`: kompletny konwencjonalny tracing | Pełna tożsamość śladu i spanu, obserwacje backendu, komponentu i wersji, weryfikacja skonfigurowanego producenta oraz równoważne uwierzytelnione pokwitowania magazynu dopuszczającego wyłącznie dopisywanie i inwentarza | Silny punkt odniesienia z tą samą istotną informacją. Oczekiwana jest równoważność odpowiedzi na zapytania z `O1`. |

Skończona rodzina zapytań obejmuje przypisanie żądania do backendu, zapisane relacje rodziców, **deklarowane** wersje komponentów oraz status weryfikacji skonfigurowanego producenta. Nie obejmuje nieujawnionego rozumowania, subiektywnej intencji, ukrytego wnętrza modelu, wszystkich działań poza instrumentacją ani rzeczywistej zawartości zainstalowanych plików binarnych. Zapisana relacja rodzica pozostaje deklaracją instrumentacji. Poświadczony inwentarz pozostaje deklaracją.

### Warunkowa niemożliwość dla `O0`

Załóżmy, że dwa wykonania `w` i `w'` spełniają `O0(w) = O0(w')`, ale `Q(w) != Q(w')`. Każdy deterministyczny obserwator otrzymujący wyłącznie `O0` musi zwrócić dla obu tę samą odpowiedź. Nie może więc mieć racji w obu przypadkach. Losowanie również nie zapewni pewności dla obu: rozkład wyników jest identyczny przy identycznym wejściu. Pojemność modelu, dłuższe prompty, łańcuch rozumowania i większe zdolności obserwowanego agenta nie odtwarzają brakującego bitu obserwacji.

Jest to stwierdzenie niezależne od rozkładu, dotyczące dokładnego odtworzenia dla **każdego** wykonania w tym włóknie. Raport oblicza również optymalny współczynnik poprawnego łącznego rozstrzygnięcia zapytań dla jawnie zrównoważonego skończonego zbioru. Ta liczba, odnosząca się do skończonego zbioru z rozkładem jednostajnym, **nie jest oszacowaniem skuteczności detekcji w rzeczywistym środowisku** i nie wolno jej tak używać.

### Warunkowe odtworzenie dla `O1`

Jeżeli każde włókno `O1` zawiera się w pewnym włóknie `O0`, a przynajmniej jedno włókno `O0` zostaje podzielone, `O1` stanowi ściśle drobniejszy podział niż `O0`. Jeżeli `Q` jest stałe w każdym włóknie `O1`, dekoder `O1` może dokładnie odtworzyć odpowiedzi na zadeklarowane zapytania w tym skończonym zbiorze. Certyfikator wyczerpująco sprawdza obie własności i dostarcza parę świadków o identycznych bajtach zwykłego logu oraz różnych uwierzytelnionych obserwacjach.

Dodatkowa zdolność wynika z dodatkowego zmierzonego i uwierzytelnionego kontekstu, a nie z wymyślania informacji przez Bielika. `O2` otrzymuje porównywalną informację i możliwości weryfikacji; certyfikat sprawdza, czy odtwarza te same zadeklarowane odpowiedzi. Nie ma przewagi w sensie teorii informacji nad równie kompletnym konwencjonalnym tracingiem.

## Założenia dotyczące zaufania i pokrycia

Wszystkie istotne działania objęte zakresem muszą przekraczać kontrolowaną granicę instrumentacji. Obserwator musi poprawnie zapisywać backend i kontekst korelacji. Rejestracje producentów muszą poprawnie wiązać rodzaj producenta, klucz i komponent. Współdzielone klucze poświadczające muszą pozostać tajne. Klucz łańcucha i zachowany checkpoint muszą pozostawać chronione. Wymagane obserwacje muszą być dostępne w pozyskanej migawce. Zegary i ważność markera interpretuje się względem zarejestrowanego czasu zdarzenia, a nie jako dowód dowolnej prawdy przyczynowej.

Skończone kontrole sprawdzają manipulację semantyczną, usunięcie końca historii przy zachowanym checkpoincie, podmianę treści SBOM, niepoświadczone deklaracje markera wewnątrz poprawnego poza tym łańcucha, braki pokrycia, niespójność czasu markera, błędne powiązania producenta i komponentu oraz kontrole usług, braku poświadczenia i sfałszowanych deklaracji AI. Pokazują również granicę: posiadacz zaufanego klucza poświadczającego AI może utworzyć poprawne poświadczenie. Przypadek kompromitacji klucza leży poza gwarancją; nie jest przedstawiany jako chroniona kontrola negatywna. Działania poza granicą obserwacji mogą pozostać nierozróżnialne.

Marker jest obserwacją routingu. Nie jest upoważnieniem ani dowodem działania AI. Dopiero poprawne poświadczenie skonfigurowanego producenta `actor_kind=ai`, powiązanego ze swoim zarejestrowanym komponentem, ustanawia ograniczone zakresem systemu `verified_ai_activity`. Weryfikuje to pochodzenie od skonfigurowanego producenta w modelu zaufania do współdzielonego klucza; nie mierzy niezależnie architektury modelu ani nie ustanawia prawdziwości każdej zapisanej deklaracji.

## Skończony model, wyczerpujący walidator i oddzielenie prawdy

Zbiory rozwojowy i holdout są rozłączne pod względem horyzontu żądań i zamrożonych zbiorów czynników:

| Podział | Horyzont żądań | Widoczne warianty | Przypisania tras | Kształty relacji rodziców | Stany producenta | Deklarowane wersje | Wykonania |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Zbiór rozwojowy | 2 | 2 | 4 | 2 | 3 | 2 | 96 |
| Holdout v2 | 4 | 3 | 16 | 3 | 4 | 3 | 1728 |

Liczebność v2 wynosi `3 × 2^4 × 3 × 4 × 3 = 1,728`. Zbiór rozwojowy i jego liczebność 96 pozostają bez zmian. Wycofany holdout v1 miał horyzont trzech żądań i 864 wykonania; zachowano go wraz z pierwotną negatywną kwalifikacją systemu i nie włączono do holdoutu wydania v2. Manifest zamrożenia i walidator odczytują zarejestrowane horyzonty z bieżącego protokołu. Generator wykonań i strukturalne warunki PASS pozostają bez zmian.

Generator wykonań emituje znormalizowane poświadczone zdarzenia przez rzeczywisty `Store` i zapisuje import komponentów wraz z jego wewnętrznym pokwitowaniem metadanych. Identyfikatory żądań i znaczniki czasu zależą wyłącznie od kolejnego indeksu żądania. Nie kodują przyszłych wyborów tras, identyfikatorów scenariuszy, etykiet podziału ani klas prawdy. Ukryty rejestr punktowania jest oddzielony od zarejestrowanych obserwacji i trafia wyłącznie do walidatora po wykonaniu projekcji.

Walidator nie wywołuje `Store.verify_chain` ani weryfikatora proweniencji systemu, aby rozstrzygnąć wynik twierdzenia. Niezależnie przelicza wyeksportowane HMAC łańcucha, uwierzytelnienie checkpointu, powiązania inwentarza i weryfikację HMAC producenta, a następnie porównuje swoje werdykty dotyczące producentów z werdyktami systemu. Sprawdza dozwolone pola obserwacji, dokładne uszczegółowienie włókien, odtworzenie odpowiedzi i prefiksy wspólne dla wykonań o różnych przyszłych przebiegach. Identyczne zarejestrowane przeszłości muszą dawać identyczne projekcje prefiksów. Jest to niezależność algorytmiczna implementacji wewnątrz repozytorium, **nie zewnętrzny audyt ani formalna weryfikacja w asystencie dowodzenia**.

Generator jest wykonywalnym, skończonym modelem operacyjnym, a nie rzeczywistym obciążeniem wdrożonego AI. Natywny mechanizm akceptacyjny musi osobno wykazać rzeczywisty udział obserwowanego modelu, rzeczywistą aktywność proxy, faktyczne wywołania analityka, pozyskane obserwacje i cytowane decyzje. Syntetyczne dane testowe, odpowiedzi zapisane w skrypcie i serwery HTTP z testów jednostkowych nie mogą spełnić tych bramek empirycznych.

## Dokładne zachowanie zadeklarowanych rozstrzygnięć deterministycznych

Niech `E` oznacza kompletną sekwencję pozyskanych zdarzeń, `C(E)` — jej skompresowaną reprezentację, `R` — wszelkie niezmienne uwierzytelnione dane resztowe potrzebne do odtworzenia pominiętych szczegółów, a `D` — dekoder. Jeżeli certyfikat wykazuje

`D(C(E), R) = E`

przy odtworzeniu dokładnej kolejności zdarzeń, wszystkich pól semantycznych i powiązanych metadanych, to każdy deterministyczny predykat `f` z zadeklarowanej rodziny spełnia

`f(D(C(E), R)) = f(E)`.

Rodzina objęta wydaniem obejmuje rekonstrukcję znormalizowanych zdarzeń; dokładne filtry tożsamości, czasu i sekwencji; pełny deterministyczny wynik `analyze_relations`, łącznie z ustaleniami, cechami, atrybucją i identyfikatorami dowodów; oraz weryfikację skonfigurowanego producenta każdego zdarzenia. Osobny skrót autorytatywnego wyniku wiąże rezultat rzeczywiście wykorzystany w sprawie. Pełne kontrole obejmują każde pozyskane surowe zdarzenie przed wyborem kontekstu.

Decyzja predykcyjna musi nastąpić przed uczeniem się na bieżącym zdarzeniu. Pominięcie wymaga dokładnego, certyfikowanego powtórzenia, a nie opinii modelu, że zmiana jest nieistotna. Tożsamość, sekwencja, czas i korelacja pozostają w rejestrze wystąpień. Zmienione atrybuty, komponenty, relacje, deklaracje markerów, nieprawidłowe lub nieznane poświadczenia, anomalie i rekordy niezbędne do cytowania pozostają widoczne albo wymuszają powrót do pełnego kontekstu. Jeżeli bajty poprawnych podpisów poszczególnych zdarzeń pozostają wyłącznie w niezmiennych danych resztowych związanych z magazynem, certyfikat musi to ujawniać: sam kontekst widoczny dla modelu **nie jest** samodzielnym bezstratnym magazynem.

Twierdzenie to nie dowodzi, że dowolny LLM wytworzy identyczną prozę lub decyzje z wejścia przedstawionego na różne sposoby. Te skutki sprawdza bramka empiryczna porównująca pary. Nie wykazuje ono również, że predykcja przewyższa zwykłą deduplikację dokładnych ram lub kodowanie długości serii. Te konwencjonalne reprezentacje bezstratne są raportowane dla tego samego korpusu. Jeżeli dorównują reprezentacji predykcyjnej albo ją przewyższają, wydanie musi ujawnić ten wynik i ograniczyć twierdzenie o zmierzonym koszcie do rzeczywiście pokonanego wariantu z pełnym surowym kontekstem.

Kontrola braku redundancji i nowości musi wykazać zero nieuzasadnionych pominięć oraz jawny powrót do pełnego kontekstu tam, gdzie jest wymagany. Niedopuszczalny jest kompresor, który usuwa trudne dowody, pomija nieudane weryfikacje lub zmienia pozyskane źródło.

## Kontrola pochodzenia metadanych w łańcuchu i skróty publikacji

Schemat bazy danych 2 zapisuje `origin` i `chain_version` w uwierzytelnionej treści każdego wpisu łańcucha. Publiczne `Store.append` zawsze zapisuje `origin=external`; wejściowe `_origin`, nazwa źródła, typ zdarzenia ani obiekt przypominający pokwitowanie nie mogą wybrać pochodzenia wewnętrznego. Tylko prywatna ścieżka transakcji używana przez `import_sbom` i `save_case` może utworzyć pokwitowanie `internal_metadata`.

Import lub sprawa są zatwierdzane atomowo wraz z pokwitowaniem wiążącym SHA-256 pełnego obiektu kanonicznego, z wyłączeniem wyłącznie dołączonego lokalizatora `chain_receipt`. Lokalizator wskazuje rzeczywiste zdarzenie, sekwencję i skrót łańcucha. Odczyty i `verify_chain` porównują zachowaną treść tabeli z uwierzytelnionym pokwitowaniem, również gdy po zmianie przeliczono zwykły skrót tabeli. Pokwitowanie sprawy wiąże proponowaną treść publikacji; opublikowanie jej w innym miejscu pozostaje oddzielną decyzją dotyczącą uprawnień i bramek wydania.

Łańcuchy zdarzeń wersji 1 pozostają weryfikowalne jako rekordy zewnętrzne. Starsze obiekty SBOM i spraw, mające wyłącznie zwykłe skróty, nie są po cichu podnoszone do rangi uwierzytelnionej historii: nie przechodzą jawnej kontroli braku pokwitowania. Ponowny import tworzy nowy, powiązany najnowszy inwentarz, ale nie uwierzytelnia starych zachowanych wierszy tabeli; nadal uniemożliwiają one uzyskanie PASS integralności całego magazynu. Aby uzyskać w pełni zweryfikowany magazyn, zainicjuj nowy stan systemu i ponownie przyjmij lub zaimportuj zaufany materiał źródłowy albo skorzystaj z przyszłej migracji poddanej oddzielnemu audytowi. Posiadacz współdzielonego klucza nadal może przeliczyć łańcuch; chronione checkpointy i ochrona kluczy pozostają konieczne. Analiza automatyczna potwierdza wyłącznie ostatnią sekwencję zakończonej strony wejścia. Pomija strony zawierające tylko wewnętrzne pokwitowania bez tworzenia sprawy i zachowuje nowe rekordy przepływu pracy, które napłynęły równolegle, dla późniejszych stron; przesunięcie kursora na koniec bazy po analizie spowodowałoby utratę tych rekordów.

## Prerejestrowane empiryczne bramki wydania

`PRODUCT_RELEASE_GATES.json` jest autorytatywnym protokołem w formacie odczytywalnym maszynowo. Zamroź go i dokładną implementację przed wygenerowaniem holdoutu. Zamroź manifest korpusu holdoutu przed sparowanymi wywołaniami modeli. Ani odpowiedzi holdoutu, ani wyniki porównawcze nie mogą służyć do wyboru implementacji lub progów. Jeżeli nieudany holdout prowadzi do nowej implementacji, zastosuj nową wersję, nową prerejestrację i nieużyty holdout.

Wydanie wymaga co najmniej trzech kompletnych, skończonych par przypadków. Każda para wykorzystuje te same rekordy źródłowe, sufit migawki, inwentarz komponentów, konfigurację zaufania, model, parametry generowania, budżet obserwacji i prawdę używaną do punktowania. Kolejność ramion jest naprzemienna i zapisywana. Koszt wejścia każdego ramienia to rzeczywiste `prompt_tokens` zgłoszone przez serwer we **wszystkich** jego wywołaniach obserwacyjnych i oceniających, wliczając nieudane próby o znanym użyciu. Brak danych o użyciu uniemożliwia PASS kosztu; liczby bajtów i szacunki tokenów nie mogą ich zastąpić. Oddzielne wywołania aktywnej analizy również muszą mieć kompletne raporty użycia wejścia, ale ujawnia się je poza mianownikiem redukcji w parach, razem z wywołaniami obserwowanego agenta i rozwojowymi. Nie jest to twierdzenie o przewadze całego przebiegu ani o przewadze ekonomicznej.

Kontekst predykcyjny musi zmniejszyć zmierzone tokeny wejściowe dopasowanych ramion o co najmniej 20% względem pełnego surowego kontekstu. Podstawą punktowanego śledzenia jest wyłącznie strukturalna lista `tracking_decisions`. Każdy rekord zawiera dokładnie `event_id`, `actor_id`, `component_id`, `trace_id`, `provenance` i logiczne `verified`. Każde pole musi odpowiadać temu samemu cytowanemu, pozyskanemu surowemu zdarzeniu, a weryfikacja producenta jest obliczana ponownie niezależnie od twierdzenia modelu. Rekordy nadmiarowe, niekompletne, sprzeczne, zduplikowane, niecytowane lub błędne powodują odrzucenie **całego** zestawu decyzji. Proza zawierająca poprawnie wyglądający ciąg pól, zaprzeczenie lub mieszankę wartości nie może uzyskać punktów; dowolna proza pozostaje poza punktowanym twierdzeniem.

Każdy przypadek predykcyjny musi mieć co najmniej tyle poprawnych decyzji dotyczących wyznaczonych obserwowanych działań, ile jego sparowany przypadek z surowym kontekstem, przy minimum jednej takiej decyzji w obu ramionach. Poprawna krotka dotycząca powtarzalnych danych wypełniających nie może zastąpić decyzji o obserwowanym działaniu. Kontrole muszą wykazać zero fałszywych strukturalnych decyzji o zweryfikowanym AI lub takich autorytatywnych klasyfikacji. Co najmniej jedna rzeczywista propozycja analityka musi pozyskać wcześniej niewidziane, dozwolone obserwacje, a przyjęta ocena końcowa musi zawierać zweryfikowaną decyzję strukturalną cytującą jedno z tych nowych zdarzeń. Wszystkie zgłoszone decyzje są walidowane przed zliczeniem podzbioru nowych dowodów. Starsze odpowiedzi bez decyzji strukturalnych pozostają jawnie niepunktowane i nie mogą zaliczyć tej bramki wydania. Niepowodzenia, ponowienia, braki danych o użyciu i wyłączenia muszą pozostać widoczne.

Są to twierdzenia dotyczące skończonego, przetestowanego korpusu. Nie stanowią statystycznej gwarancji niepogorszenia dla całej populacji, uniwersalnej obietnicy przepustowości, wyniku ekonomicznego bez pełnego rozliczenia kosztów ani globalnego rankingu modeli. Publikacja jest niedopuszczona, jeżeli którejkolwiek wymaganej bramki brakuje, jej wynik jest negatywny, nierozstrzygający lub został unieważniony zmianą źródeł po zamrożeniu.

## Polecenia

Uruchom certyfikację rozwojową bez wykorzystania holdoutu:

```bash
python -m validation.structural_proof --split development --output runtime/structural-development.json
```

Po przeglądzie implementacji i protokołu utwórz nowy manifest zamrożenia:

```bash
python -m validation.structural_proof --freeze runtime/source-freeze.json
```

Następnie uruchom nienaruszony holdout względem dokładnie tych plików:

```bash
python -m validation.structural_proof --split holdout --freeze-manifest runtime/source-freeze.json --output runtime/structural-holdout.json
```

Ścieżki wyjściowe pozwalają wyłącznie tworzyć nowe pliki, aby zapobiec cichemu zastępowaniu dowodów. Raport strukturalny zawsze ustawia `release_authorized=false`; dopiero kompletna ocena bramek wydania wraz z dowodami rzeczywistego udziału modelu może dopuścić publikację w określonym zakresie.

## Odniesienia do specyfikacji

Importer SBOM implementuje zadeklarowany podzbiór na podstawie [schematu komponentów i zależności CycloneDX](https://github.com/CycloneDX/specification/blob/master/schema/bom-1.6.schema.json) oraz [definicji relacji SPDX 2.3](https://spdx.github.io/spdx-spec/v2.3/relationships-between-SPDX-elements/). Żadna ze specyfikacji nie czyni z zaimportowanego dokumentu dowodu działania oprogramowania. Powyższe argumenty dotyczące kanału obserwacji i deterministycznego dekodera przedstawiono bezpośrednio wraz z ich założeniami; nie zależą od twierdzenia o wyniku benchmarku modelu.
