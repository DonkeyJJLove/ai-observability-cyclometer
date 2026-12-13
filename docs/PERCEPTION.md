# Kontekst predykcyjny z dokładnym zachowaniem dowodów

Dokumentacja wersji **0.1.1**, po polsku. [Wersja archiwalna wykorzystana przy kwalifikacji](https://github.com/DonkeyJJLove/ai-observability-cyclometer/blob/b16acd67ff8fd13b455e5afb45b28d9acf9f9946/docs/PERCEPTION.md). Tłumaczenie zachowuje zakres i warunki oryginału.

## Zaimplementowana korzyść i jej granice

System może ograniczyć powtarzalne szczegóły zdarzeń przesyłane do kosztownego lokalnego modelu, nadal przyjmując, przechowując, weryfikując i analizując każde pozyskane surowe zdarzenie. Udostępnia również chronologiczną prognozę: jakiej ramy semantycznej i relacyjnej oczekiwano jako następnej, czy oczekiwanie zgadzało się z rzeczywistą obserwacją oraz które zdarzenia wymagały zachowania, ponieważ były nowe lub nieoczekiwane.

Za tę prognozę odpowiada niedrogi predyktor deterministyczny. Nie stanowi ona twierdzenia, że słabszy model językowy odtworzył ukryte rozumowanie silniejszego. Osobne [uzasadnienie strukturalnej obserwowalności](STRUCTURAL_ADVANTAGE.md) wyjaśnia, jak uwierzytelniony kanał obserwacji może ujawnić rozróżnienie nieobecne w zwykłych logach, przy jawnych założeniach dotyczących pokrycia obserwacyjnego i zaufania. Równie kompletny konwencjonalny tracing zawiera te same istotne informacje. Kompresja kontekstu jest porównaniem kosztów implementacji, odrębnym od twierdzenia dotyczącego kanału informacyjnego.

Nie ustanowiono globalnego ograniczenia błędów fałszywie ujemnych, gwarancji uniwersalnego wykrywania AI ani gwarancji dotyczącej aktywności poza granicami instrumentacji. Publikacja wymaga spełnienia całego wcześniej zarejestrowanego zestawu bramek strukturalnych i bramek z rzeczywistymi modelami. Same testy oprogramowania, oszczędność bajtów i poprawny certyfikat rekonstrukcji nie spełniają tych warunków.

## Interfejsy publiczne

```python
case = run_analysis(
    store,
    client,
    filters={"actor_id": "actor-p17"},
    limit=20,
    observation_budget=500,
    max_rounds=0,
    perception_mode="predictive_context",
    snapshot_last_seq=frozen_sequence,
    initial_after_seq=0,
    trusted_producers=trusted_producers,
)
```

Domyślny tryb to `predictive_context`. Wariantem odniesienia jest `full_model_context`. Oba korzystają z tych samych wierszy źródłowych, weryfikatora pochodzenia, analizatora deterministycznego, pól przeznaczonych dla modelu, bazowych promptów, katalogu i budżetu kontekstu. Wariant odniesienia przesyła szczegóły każdego wiersza. Tryb predykcyjny może zastąpić szczegóły certyfikowanego powtórzonego wiersza zwięzłym wpisem wystąpienia, wskazującym zachowanego reprezentanta. Nie otrzymuje dodatkowych danych prawdy odniesienia używanych do punktowania ani uprzywilejowanej odpowiedzi.

W zwykłym użyciu `snapshot_last_seq` jest opcjonalny. Jeżeli zostanie podany, musi mieścić się między zerem a `last_seq` bieżącego checkpointu. Ustala górną granicę danych źródłowych dla porównań wykonywanych kolejno, nawet gdy zapis pierwszej sprawy dopisuje wewnętrzne pokwitowanie jej publikacji. Sparowane pomiary kosztu używają `max_rounds=0`, aby różne wybory dodatkowych obserwacji przez model nie zmieniały danych źródłowych. Przyjęcie rzeczywistych dodatkowych obserwacji sprawdza się osobno.

Inwentarz komponentów jest wybierany z uwzględnieniem tej samej górnej granicy sekwencji. Zakres sprawy wiąże identyfikator wybranego importu, skrót inwentarza i uwierzytelnione wewnętrzne pokwitowanie; późniejszy import nie może niejawnie wejść do wcześniejszej analizy ani do drugiego ramienia zamrożonego porównania. Konfiguracja producentów jest kopiowana na początku analizy i również musi pozostać identyczna w obu ramionach porównania.

Kursor początkowy jest oddzielony od zakresu obserwacji historycznych. Wcześniejsze pasujące wiersze nadal można pozyskać przez katalog służący wyłącznie do odczytu. Wewnętrzne pokwitowania ewidencyjne pozostają w uwierzytelnionym magazynie, ale są wyłączone z dowodów przebiegu działania i dowodów przekazywanych modelowi oraz uwzględniane w rozliczeniu budżetu wierszy.

API selektora ma postać:

```python
result = select_perception(
    events,
    relation_analysis,
    mode="predictive_context",
    trusted_producers=trusted_producers,
    protected_ids=newly_acquired_ids,
    snapshot_last_seq=frozen_sequence,
    max_context_chars=48_000,
)
# result: {"context": dict or None, "receipt": dict, "eligible": bool}
```

`encode_frames(events, trusted_producers)` zwraca wewnętrzne archiwum, zapisy predykcji i wiersze uporządkowane według sekwencji przyjęcia do magazynu. `decode_frames(archive)` dokładnie odtwarza te wiersze. Archiwum zawiera surowe dane i pozostaje w pamięci; zapisana sprawa przechowuje odwołania do danych w magazynie i skróty wiążące ich treść zamiast powielać wszystkie surowe logi i bajty poświadczeń.

## Prognoza powstająca przed poznaniem bieżącej ramy

Zdarzenia są przetwarzane według rosnącej, uwierzytelnionej sekwencji magazynu. Jest to kolejność przyjęcia danych; znaczniki czasu zdarzeń pozostają zapisanymi obserwacjami i mogą być z nią niezgodne. Każda krotka aktora, sesji i śladu ma własną historię prognoz. Brak kontekstu korelacji wymusza zachowanie pełnych szczegółów.

Predyktor korzysta z indeksów dwóch poprzednich ram. Przewiduje jednoznacznie najczęściej występującą następną ramę dopiero po co najmniej dwóch zgodnych obserwacjach takiego następstwa w przeszłości. Remis lub niewystarczające wsparcie historyczne powodują powstrzymanie się od prognozy. Następnie bieżące zdarzenie jest parsowane i sprawdzane, wynik zostaje zapisany i dopiero potem aktualizowana jest tabela następstw.

Przyszłe zdarzenie nie może zmienić wcześniejszej prognozy. Ustalenia dotyczące całej migawki i granice ram mogą później dodać wymagania zachowania szczegółów; nie mogą zmienić zapisanej prognozy opartej wyłącznie na przeszłości ani dopuścić pominięcia, które w przeciwnym razie nie byłoby certyfikowane. Testy własności porównują pełne prefiksy predykcji z prefiksami zakodowanymi niezależnie oraz z sekwencjami, których przyszłą część zastąpiono wrogą treścią.

## Co oznacza równość ram

Kontrola dokładności porównuje kanoniczne **bajty** ramy, a nie ocenę podobieństwa wygenerowaną przez model ani samą zgodność skrótów. Rama obejmuje wszystkie merytoryczne pola zdarzenia, kompletne atrybuty, informacje o źródle i pochodzeniu zapisu, profil proweniencji oraz opis relacji. Odmiennej treści zdarzenia nie można ukryć za podobnym krótkim podglądem.

| Klasa pól | Sposób postępowania |
| --- | --- |
| Aktor, sesja, ślad, komponent, rodzic, typ zdarzenia, działanie, wynik, czas trwania i źródło | Wymagana jest dokładna równość ram. |
| Atrybuty, w tym zagnieżdżone komunikaty, markery, wersje komponentów i pola komponentu docelowego | Są porównywane w całości; zmiana końcówki lub wartości zagnieżdżonej tworzy inną ramę. |
| Identyfikator zdarzenia, sekwencja przyjęcia i zaobserwowany znacznik czasu | Są zachowane dla każdego wystąpienia w widocznym rejestrze zdarzeń. |
| Relacje czasowe | Rama zawiera dokładne całkowitoliczbowe odstępy w mikrosekundach względem poprzedniego zdarzenia w tej samej historii i względem znanego rodzica. Ujemna różnica czasu lub niejednoznaczna kolejność wymuszają zachowanie szczegółów. |
| Kontekst relacyjny | Obejmuje skrót wiążący poprzednią ramę semantyczną, widoczność rodzica w przeszłości, skrót wiążący treść semantyczną rodzica i układ ostatnich ról komponentów. |
| Poprawne poświadczenie producenta | Każdy surowy wiersz jest weryfikowany niezależnie. Rama wiąże wynik weryfikacji, producenta, rodzaj aktora, skonfigurowany komponent i wewnętrzną tożsamość konfiguracji zaufania. |
| Bajty HMAC poszczególnych zdarzeń | Pozostają w surowych danych właściwych danemu wystąpieniu, przechowywanych w magazynie; mogą się różnić przy zmianach identyfikatora lub czasu, nawet gdy zweryfikowana merytoryczna rama się powtarza. |
| Niepoprawne lub nieznane poświadczenie | Obowiązkowo zachowuje się pełne szczegóły. Powtarzający się niepoprawny podpis nie staje się zaufany wskutek powtarzania. |
| Skrót łańcucha, znacznik czasu przyjęcia i inne dane magazynowe właściwe poszczególnym wystąpieniom | Są zachowywane przez dokładną rekonstrukcję i wiązane skrótami surowych rekordów; nie są usuwane z magazynu. |

Niezgodności markerów lub tożsamości, zmienione relacje, zmienione merytoryczne atrybuty, nowe komponenty i zmienione profile określające podstawę rozstrzygnięcia wymagają zatem zachowania pełnych szczegółów albo przejścia do trybu zastępczego z powodu budżetu kontekstu. Istniejąca rama pojawiająca się w nieoczekiwanym kontekście prognozy również pozostaje pełna, nawet jeżeli zwykła deduplikacja mogłaby przedstawić ją przez odwołanie.

Przewidywalność nie czyni obserwacji prawdziwą. Zatruty log pozostaje niezaufanymi danymi. Wykonanie narzędzi proponowane przez model i zmiany atrybucji nadal podlegają tej samej walidacji analityka co w trybie pełnego kontekstu.

## Zachowanie szczegółów i rejestr powtarzających się zdarzeń

Każde cytowanie dowodu w deterministycznym ustaleniu pozostaje reprezentowane w zbiorze zdarzeń widocznym dla modelu. Wszystkie zdarzenia istotne dla ustaleń dotyczących bezpieczeństwa oraz cytowania spoza kategorii rutynowych zachowują pełne szczegóły, niezależnie od skróconych list cytowań prezentowanych w widoku. Rutynowe cytowania dotyczące zweryfikowanego producenta i powtarzalnych motywów mogą korzystać z dokładnego rejestru wystąpień, przy zachowaniu pełnych szczegółów pierwszego i ostatniego cytowanego wystąpienia oraz reprezentantów każdej ramy. Reguła nie zależy od tego, czy wyświetlana lista cytowań zawiera akurat 24, 40 czy więcej identyfikatorów zdarzeń. Zachowywane są także nowo pozyskane obserwacje, wskazani rodzice, pierwsze i ostatnie wystąpienie ramy, ramy nowe lub nieoczekiwane, niepoprawna proweniencja, brak kontekstu korelacji i rozbieżności czasowe.

Oba tryby używają `event_table_v1`: `event_columns` określa nazwy poszczególnych pozycji w `event_rows`, a `provenance_columns` określa nazwy poszczególnych pozycji w `provenance_profiles`. Każdy wiersz zawiera indeks profilu zamiast powtarzać te same klucze profilu. Atrybuty pozostają kompletnymi obiektami. Listy `evidence_seq` w ustaleniach odwołują się do unikalnej kolumny `_seq`; odpowiedź nadal musi cytować rzeczywiste wartości `event_id`. To wspólne dokładne kodowanie zmniejsza narzut JSON i schematu w jednakowy sposób dla obu ramion.

`occurrence_columns` ma wartość `["event_id", "_seq", "occurred_at"]`. Dla certyfikowanego powtórzenia kontekst zawiera grupę taką jak:

```json
{
  "representative_event_id": "p-0003",
  "count": 2,
  "occurrences": [
    ["p-0045", 45, "2026-01-01T00:00:44Z"],
    ["p-0046", 46, "2026-01-01T00:00:45Z"]
  ]
}
```

Wystąpienie dziedziczy powtarzające się pola reprezentanta i jego zweryfikowany profil proweniencji, zachowując własną tożsamość, czas i sekwencję. Każde wystąpienie nadal wskazuje rzeczywiste pozyskane zdarzenie. Model może zacytować poprawne wystąpienie z rejestru, ponieważ reprezentowane przez nie pola i tożsamość są widoczne; nie może wymyślać nowego identyfikatora ani cytować rekordu spoza pozyskanego kontekstu.

Żaden nowy atrybut nie jest niejawnie skracany, aby zmieścić dane. Jeżeli wymagany kontekst modelu nie mieści się w tym samym stałym budżecie znaków, którego używa pełny wariant odniesienia, wywołanie modelu nie następuje, a końcowa sprawa odnotowuje przejście do analizy deterministycznej. Każdy pozyskany surowy wiersz nadal uczestniczy w kontrolach deterministycznych.

`model_context_events(context)` dekoduje kompletną projekcję przeznaczoną dla modelu, a `context_evidence_ids(context)` zwraca jej rzeczywiste identyfikatory zdarzeń. Selektor sprawdza `model_projection_reconstruction_equal`, zanim dopuści wywołanie. Jest to kontrola odrębna od odtworzenia surowych zdarzeń: indywidualne podpisy i dane magazynowe właściwe wystąpieniom pozostają w uwierzytelnionym magazynie. Wspólny prompt pomija powielone akapity standardowych zastrzeżeń i powtarzające się losowe identyfikatory w ustaleniach; stanowiące ich podstawę fakty oraz mapowanie sekwencji na zdarzenia pozostają dostępne w obu trybach.

## Dokładny zakres certyfikacji

Niech `E` oznacza wszystkie pozyskane wiersze uporządkowane według sekwencji. Wewnętrzny koder tworzy ramy i dane właściwe poszczególnym wystąpieniom, a implementacja sprawdza dokładną równość bajtów po dekodowaniu:

\[
D(C(E), R) = E.
\]

`R` obejmuje tu niezmienne dane przechowywane w magazynie i właściwe poszczególnym wystąpieniom, takie jak indywidualne bajty poświadczeń i metadane magazynowe. Sam prompt przesyłany do modelu **nie jest samodzielnym bezstratnym zapisem danych**. Pokwitowanie jawnie ustawia `decoder_requires_store_backed_residuals=true` i `standalone_model_context_lossless=false`.

Przy założeniach dotyczących integralności źródła, konfiguracji i dekodera dokładne odtworzenie zachowuje zadeklarowaną rodzinę zapytań deterministycznych: filtry tożsamości, czasu i sekwencji, weryfikację skonfigurowanego producenta dla każdego zdarzenia oraz kompletny wynik obejmujący deterministyczne ustalenia, cechy, atrybucję i dowody. Sprawa korzysta z wyniku analizatora dla pełnego surowego źródła, a osobny skrót wiąże wynik stanowiący podstawę rozstrzygnięcia.

Skróty identyfikują i wiążą bajty; same skróty nie uwierzytelniają nieuczciwego źródła ani nie zastępują chronionych checkpointów i weryfikacji łańcucha. Zaufanie do danych właściwych wystąpieniom zależy od założeń dotyczących magazynu, łańcucha i poświadczeń opisanych w dokumentacji systemu. Poprawne HMAC również zależą od ochrony kluczy i zgodnej z prawdą instrumentacji producenta.

Certyfikat nie dowodzi, że dowolny tekst, rozumowanie lub decyzje modelu pozostają identyczne po zmianie reprezentacji. Zawsze ustawia `model_text_equivalence_certified=false`. Przyjęta odpowiedź modelu nadal wymaga poprawnych cytowań i niezmiennych kontroli proweniencji, a porównawcza jakość decyzji pozostaje empiryczną bramką dopuszczenia wydania.

## Rzetelne konwencjonalne warianty odniesienia i przypadki niepowodzenia

Pokwitowanie zawiera również serializację dwóch alternatywnych reprezentacji tego samego źródła, ram, reguł ochrony i kontroli proweniencji:

- **Deduplikacja dokładnych ram** używa reprezentanta zawsze, gdy dokładnie taka rama już wystąpiła i nie obowiązuje żadna reguła nakazująca zachowanie szczegółów.
- **Kodowanie długości serii** zastępuje wyłącznie kwalifikujące się kolejne powtórzenia tej samej ramy.

Są to porównania liczby bajtów kontekstu. Nie wywołują modelu ani nie stanowią twierdzenia o zmierzonej jakości odpowiedzi. Deduplikacja dokładnych ram może dorównać bardziej restrykcyjnemu selektorowi wymagającemu zgodności z predykcją lub go przewyższyć. Jeżeli tak się dzieje, system raportuje taki wynik; nie może twierdzić, że predykcja tworzy więcej informacji albo daje lepszą kompresję niż równoważny bezstratny wariant odniesienia.

Źródła o unikalnych atrybutach, zmieniających się licznikach, nowej nieznanej proweniencji, nieprzewidywalnych odstępach czasu lub licznych chronionych anomaliach mogą dawać niewielką korzyść z pomijania szczegółów albo nie dawać jej wcale. Zmienność czasowa w mikrosekundach jest zachowywana, a nie zaokrąglana w celu uzyskania lepszego wyniku. Kontrola bez redundancji zwraca pełny kontekst z `fallback_reasons=["no_certified_repetition"]`. Jeżeli reprezentacja powtórzeń nie jest mniejsza, zwracany jest pełny kontekst z `compression_not_smaller`. Są to jawne powroty do reprezentacji zastępczej; poprawna ocena modelu korzystającego z pełnego kontekstu nadal może zostać przyjęta.

## Pokwitowania i sparowane pomiary

Każda sprawa zapisuje `perception.receipts`. Końcowy wpis jest wskazywany przez `perception.final_receipt_index`. Każde pokwitowanie rzeczywistego wywołania modelu odsyła do odpowiedniego wpisu przez `perception_receipt_index`; podgląd selektora bez rzeczywistego wywołania ma `model_call_attempted=false`.

| Pole pokwitowania | Znaczenie |
| --- | --- |
| `original_event_count`, `shown_event_count`, `omitted_event_count` | Pierwotne pozyskane wiersze, pokazane wiersze z pełnymi szczegółami oraz wiersze reprezentowane przez rejestr; liczba pierwotnych wierszy jest równa sumie pokazanych i pominiętych. |
| `source_events_sha256`, `source_membership_sha256` | Skróty wiążące dokładne wiersze źródłowe i uporządkowany zbiór par tożsamości oraz sekwencji. |
| `shown_membership_sha256`, `omitted_membership_sha256` | Skróty wiążące dwa rozłączne zbiory przynależności do sposobów reprezentacji. |
| `reconstruction_sha256`, `input_reconstruction_equal` | Kontrola dokładnego odtworzenia surowych zdarzeń. |
| `model_projection_reconstruction_equal` | Dokładne odtworzenie wszystkich pól przeznaczonych dla modelu z rzeczywistej reprezentacji kolumnowej i rejestru wystąpień. |
| `model_context_format`, `context_sha256` | Wersja formatu transmisji i skrót wiążący rzeczywisty zserializowany kontekst dowodowy. |
| `authority_sha256` | Skrót wiążący wynik deterministyczny używany przez sprawę. |
| `protected_evidence_ids`, `all_protected_retained` | Wiersze objęte obowiązkową ochroną i kontrola ich zachowania. |
| `full_detail_citation_evidence_ids`, `security_protected_evidence_ids` | Wyznaczone wystąpienia cytowań i wszystkie zdarzenia współtworzące ustalenia spoza kategorii rutynowych, wymagające pełnych szczegółów. |
| `finding_citation_evidence_ids`, `all_finding_citations_represented` | Wszystkie cytowania w ustaleniach, każde reprezentowane przez pełne szczegóły albo dokładny rejestr rutynowych wystąpień. |
| `novel_evidence_ids`, `unexpected_evidence_ids`, `new_evidence_ids` | Nowe ramy, nietrafione prognozy i nowo pozyskane obserwacje. |
| `decisions`, `retention_reason_counts` | Powody zachowania szczegółów dla poszczególnych zdarzeń i zbiorcze liczniki ich zachowania. |
| `omission_references` | Identyfikator zdarzenia, sekwencja, identyfikator reprezentanta i skrót surowego rekordu dla każdego wiersza, którego szczegóły pominięto. |
| `context_bytes`, `full_context_bytes` | Rzeczywiste rozmiary kanonicznie zserializowanego kontekstu, z wyłączeniem wspólnych promptów systemowych. |
| `exact_frame_baseline_context_bytes`, `run_length_baseline_context_bytes` | Rozmiary alternatywnych konwencjonalnych reprezentacji kontekstu. |
| `predictor`, `guard_wall_ms` | Liczniki predykcji opartych wyłącznie na przeszłości, reguły wymaganego wsparcia i rzeczywisty czas działania selektora. |
| `fallback`, `fallback_reasons`, `status` | Jawne wyniki oznaczające brak korzyści, niepoprawne metadane lub ograniczenie budżetu kontekstu. |

W rzeczywistym porównaniu kosztu należy przed wywołaniami na zbiorze odłożonym zamrozić wiersze źródłowe, migawkę, inwentarz komponentów, konfigurację zaufania, ustawienia modelu i protokół wydania. Oba ramiona muszą dostarczyć przyjęte, niezdegradowane sprawy z cytowaniami, oparte na tych samych zobowiązaniach skrótowych dotyczących źródła i podstawy rozstrzygnięcia. Należy porównać rzeczywiste `prompt_tokens` zgłoszone przez serwer we wszystkich próbach wywołań. Liczba bajtów kontekstu, odgadywana liczba tokenów i pozorowane odpowiedzi modelu nie mogą zastąpić rzeczywistych pokwitowań użycia. Wcześniej zadeklarowane decyzje należy punktować niezależnie od reprezentacji oraz zachować niepowodzenia i kontrprzykłady.

Jakość decyzji jest oceniana za pomocą ścisłych krotek `tracking_decisions`, których wartości i przynależność do cytowanych dowodów są niezależnie sprawdzane ponownie względem surowych danych. Każda przekazana krotka musi być poprawna; dodatkowa błędna lub sprzeczna krotka unieważnia cały zestaw. Wyjaśnienia w swobodnym tekście pozostają poza punktowaniem tej bramki, a odpowiedź bez decyzji strukturalnych nie może jej zaliczyć. Poprawne krotki dotyczące niepowiązanych zdarzeń tła nie spełniają wcześniej zarejestrowanego wymagania śledzenia działań obserwowanego producenta.

## Ukierunkowana weryfikacja

```sh
python -m unittest discover -s tests -p test_perception.py -v
python -m unittest discover -s tests -p test_analyst.py -v
```

Testy obejmują bezstratną rekonstrukcję i równoważność zadeklarowanych filtrów dla zróżnicowanych sekwencji; niezmienniczość prefiksów predykcji; dokładne wykrywanie nowości atrybutów, relacji, markerów i czasu; zatrute komunikaty; nowe poprawne HMAC w porównaniu z manipulacją i nieznanymi producentami; niezmienioną podstawę rozstrzygnięcia między trybami dla zamrożonego wejścia; obowiązkowe zachowanie szczegółów; jawny powrót do pełnego kontekstu przy braku redundancji; oraz równość wejść modelu w wariancie odniesienia i trybie zastępczym. Są to kontrole implementacji, odrębne od wyników rzeczywistych modeli na zbiorze odłożonym.
