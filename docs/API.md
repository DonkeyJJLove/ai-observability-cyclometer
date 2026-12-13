# API operatora

Domyślny adres: `http://127.0.0.1:18880`. Wszystkie `/api/*` wymagają nagłówka `Authorization: Bearer TOKEN`. Token odczytuje się z prywatnego stanu. API akceptuje wyłącznie swój `Host` i zgodne pochodzenie przeglądarki; nie udostępnia CORS dowolnym witrynom. Sekretów nie przesyła się jako parametrów URL.

`GET /health` oraz dokładne ścieżki panelu `/`, `/app.js`, `/style.css` nie wymagają tokenu i nie ujawniają logów. `health=ok` potwierdza odpowiedź serwera HTTP. Stan modeli, watcherów i budżetu wymaga `/api/status`.

## Odczyty

| Metoda i ścieżka | Zawartość |
| --- | --- |
| `GET /api/status` | Liczniki magazynu, checkpoint, zdrowie, skonfigurowany model i trwały budżet. |
| `GET /api/events?limit=200&after_seq=0` | Kolejna strona zdarzeń w kolejności sekwencji; `events` i `next_seq`. |
| `GET /api/cases?limit=50` | Zapisane sprawy, maksymalnie 100 w odpowiedzi. |
| `GET /api/cases/CASE_ID` | Jedna sprawa wraz z poświadczonym pokwitowaniem. |
| `GET /api/components` | Zaimportowany podzbiór komponentów i zależności. |
| `GET /api/checkpoint` | Checkpoint bieżącego końca łańcucha. |
| `GET /api/verify` | Sprawdzenie aktualnego łańcucha i związanych artefaktów. |

Zdarzenia można filtrować dokładną wartością `actor_id`, `session_id`, `trace_id`, `event_type` lub `component_id`; `since` i `until` określają granice czasu. Pusta tożsamość pozostaje brakiem tożsamości. Strona ma od 1 do 1000 rekordów. Dla wielu stron stałego eksportu użyj CLI `export`, które zamraża sufit sekwencji; kolejne zwykłe zapytania API mogą widzieć dopisywane dane.

## Zmiany i analiza

Żądania POST mają jeden `Content-Length`, `Content-Type: application/json`, obiekt JSON oraz co najwyżej 1 MiB. Powtórzone klucze i wartości niefinitywne są odrzucane. Nie używaj transferu chunked do tego API.

`POST /api/events`:

```json
{"source":"owned-service","events":[{"event_id":"evt-001","occurred_at":"2026-12-13T10:00:00Z","actor_id":"worker-1","session_id":"session-001","trace_id":"trace-001","component_id":"worker","event_type":"task.completed","action":"summarize","outcome":"ok","attributes":{"record_count":12}}]}
```

Partia zawiera od 1 do 500 rekordów. Odpowiedź podaje przyjęte, zduplikowane i odrzucone rekordy z indeksami. Partia nie jest transakcją „wszystko albo nic”: przyjęte elementy pozostają zapisane przy odrzuceniu innych. To samo `event_id` i ta sama treść jest idempotentne; sprzeczna treść nie nadpisuje dowodu. `source` jest etykietą danych, nie uprawnieniem producenta.

`POST /api/sbom` przyjmuje cały dokument obsługiwanego podzbioru CycloneDX lub SPDX. Lista pominiętych/nieobsługiwanych struktur pozostaje w wyniku. Import tworzy wewnętrzne pokwitowanie, którego klient nie może utworzyć przez podstawienie pola `_origin`.

`POST /api/analyze`:

```json
{"filters":{"session_id":"session-001"},"limit":20,"max_rounds":2,"observation_budget":500,"perception_mode":"predictive_context"}
```

`limit` określa początkowe okno w kolejności sekwencji; nie jest liczbą „najświeższych” rekordów. `initial_after_seq` przesuwa początek tego okna; dodatkowy odczyt może sięgnąć do starszego, powiązanego dowodu w tym samym filtrze. Dozwolone tryby to `predictive_context` oraz `full_model_context`. `max_rounds` wynosi od 0 do 2. Dodatkowe odczyty są zakotwiczone w zebranych dowodach i nie przekraczają pierwotnego filtra ani zamrożonej sekwencji. `snapshot_last_seq` pozwala wskazać wcześniejszy sufit przy odtwarzaniu tej samej obserwacji. Nie umożliwia cofania magazynu lub zmiany dowodów. Wewnętrzne pokwitowania spraw i importów są widoczne w magazynie, ale nie stają się ponownie dowodem działania instrumentowanego procesu.

Sprawa zawiera m.in. `case_id`, `attribution`, `findings`, `evidence_ids`, `model_used`, `model_assessment`, jawne ograniczenia, pokwitowania wywołań oraz `perception`. Model zwraca `tracking_decisions`: rekordy z dokładnym `event_id`, `actor_id`, `component_id`, `trace_id`, `provenance` i logicznym `verified`. Każdy rekord musi zgadzać się z pozyskanym i zacytowanym zdarzeniem oraz niezależnie przeliczoną weryfikacją producenta. Błędny rekord odrzuca cały zestaw. Starsza odpowiedź bez tych rekordów pozostaje nieoceniona w bramce tropienia. Nazwy techniczne certyfikatu kontekstu opisano w [PERCEPTION.md](PERCEPTION.md). Ocena modelu nie nadpisuje deterministycznej podstawy pochodzenia. Nieznane cytowania i bezpodstawne podniesienie do potwierdzonego AI powodują odrzucenie odpowiedzi modelu.

`POST /api/verify` przyjmuje `{"checkpoint":{...}}`, aby sprawdzić również zgodność z zachowanym checkpointem. `POST /api/shutdown` przyjmuje `{}` i zwraca `202` przed zamknięciem własnej usługi.

## Błędy i ograniczenia

`400` oznacza nieprawidłowe dane, `401` brak poprawnego tokenu, `403` obce pochodzenie, `409` konflikt analizy lub operacji na stanie, `413` przekroczony rozmiar, `421` niezgodny Host, `503` wyczerpanie limitu połączeń. Szczegóły lokalnych wyjątków nie są ujawniane przez API. Maksymalna serializowana odpowiedź ma 16 MiB; przy większej stronie wybierz mniejszy limit.

API obsługuje maksymalnie 12 jednoczesnych połączeń. Jest przeznaczone do lokalnej obsługi i integracji, nie do bezpośredniego udostępniania publicznego. Jeden token ma uprawnienia operatora całego stanu. Wielu dzierżawców, osobne role i zewnętrzna autoryzacja nie należą do zakresu tej wersji.
