# Integracja źródeł

## Zdarzenie i korelacja

Format podstawowy to JSONL: jeden obiekt na wiersz, UTF-8. `event_id` identyfikuje zdarzenie, `actor_id` producenta działania w danym źródle, `session_id` ciąg pracy, `trace_id` ślad wykonania, `parent_id` identyfikator zadeklarowanego rodzica, a `component_id` komponent. To odrębne osie. Identyfikator sesji nie zastępuje śladu ani podmiotu.

Wypełniaj wyłącznie informacje, które źródło rzeczywiście posiada. Brakujące tożsamości pozostają puste. Jeżeli nie ma czasu zdarzenia, normalizacja zapisuje czas przyjęcia z oznaczeniem jego źródła. Nie wolno przedstawiać go jako precyzyjnego czasu wykonania. Podpis producenta powstaje po normalizacji, tak aby sprawdzane pola były dokładnie tymi, które trafią do magazynu.

`event_type`, `action`, `outcome`, `duration_ms` i obiekt `attributes` opisują obserwację. Dowolny tekst, w tym instrukcja przypominająca polecenie dla modelu, pozostaje treścią danych. Podane z zewnątrz pola magazynu nie nadają praw wewnętrznego zapisu.

Podstawowe ograniczenia zdarzenia: 256 KiB po reprezentacji, głębokość 12, 4096 węzłów i tekst do 16384 znaków. Czytnik pliku ma dodatkowo granicę długości wiersza, domyślnie 1 MiB. Za duży lub niejednoznaczny rekord jest liczony jako odrzucony; nie jest sukcesem importu.

## Istniejące formaty

```text
python -m ai_observatory --state PATH ingest APP.jsonl --format jsonl --mapping examples/field-map.json
python -m ai_observatory --state PATH ingest APP.log --format text
```

Mapowanie łączy docelowe pola z prostymi ścieżkami w obiekcie, np. `trace.id`. Nie wykonuje wyrażeń, kodu ani szablonów. Zachowuje pozostałe właściwości do normalizacji. Tryb tekstowy umożliwia przechowanie komunikatu i rozpoznanego prefiksu czasu, ale nie odgaduje brakujących relacji. Dla syslog, Windows Event Log, OpenTelemetry lub produktu SIEM należy skonfigurować eksport/mapping rzeczywistych pól źródła; ta wersja nie deklaruje natywnego kolektora każdego formatu.

## Poświadczenie własnego komponentu

Rejestrację wykonuje operator przez `producer`. Producent otrzymuje swój prywatny plik poświadczenia. Fragment integracji istniejącej aplikacji:

```python
import json
from pathlib import Path
from ai_observatory.events import normalize_event
from ai_observatory.provenance import sign_event

credential = json.loads(Path(PRIVATE_CREDENTIAL_PATH).read_text(encoding="utf-8"))
observed = normalize_event({
    "event_id": real_action_id,
    "occurred_at": actual_completion_time_utc,
    "actor_id": real_actor_id,
    "session_id": real_session_id,
    "trace_id": response_trace_id,
    "component_id": credential["component_id"],
    "event_type": "model.action.completed",
    "action": actual_action_name,
    "outcome": actual_result_status,
    "attributes": {"response_sha256": response_digest},
}, source="instrumented-component")
signed = sign_event(observed, bytes.fromhex(credential["key_hex"]), credential["producer"])
# Zapisz signed jako JSONL lub prześlij do własnego /api/events.
```

Wartości `real_*` i `actual_*` pochodzą z rzeczywistego wykonania aplikacji. Samo posiadanie klucza nie sprawdza prawdziwości wszystkich tych twierdzeń. Nie podpisuj zdarzenia „wykonano”, zanim obserwowany skutek rzeczywiście wystąpi. Nie umieszczaj klucza, treści poufnego promptu ani danych uwierzytelniających w `attributes`.

Pełny [przykład observed_agent.py](../examples/observed_agent.py) pokazuje lokalny model wybierający spośród trzech odczytów demonstracyjnej usługi. Kod wykonujący dopuszcza tylko te działania i wiąże odpowiedź proxy z podpisanym zdarzeniem. To wzorzec instrumentacji, nie agent ofensywny i nie narzędzie do wykonywania dowolnych poleceń modelu.

## SBOM

```text
python -m ai_observatory --state PATH sbom examples/sample.cdx.json
```

Importer wspiera deklarowany podzbiór komponentów i zależności CycloneDX 1.4–1.7 oraz pakietów i relacji SPDX 2.3. Identyfikatory komponentów logów powinny odpowiadać `bom-ref` lub właściwym identyfikatorom importu. Brak deklaracji zależności jest nieznanym pokryciem, nie automatycznie pustą listą dozwolonych zależności.

Nieobsługiwane sekcje, np. usługi/compositions CycloneDX czy szczegółowe pliki SPDX, nie zostają awansowane do pełnej walidacji schematu. Zgodność porównywana jest z deklarowanym inwentarzem. Oficjalne odniesienia: [CycloneDX](https://cyclonedx.org/specification/overview/) i [relacje SPDX 2.3](https://spdx.github.io/spdx-spec/v2.3/relationships-between-SPDX-elements/).

## Pochodzenie a zachowanie

Poświadczenie `actor_kind=ai` daje ograniczoną odpowiedź: zapis pochodzi od skonfigurowanego producenta przypisanego do wskazanego komponentu, o ile jego klucz i konfiguracja pozostają zaufane. Podobieństwo sekwencji do działania AI jest inną, słabszą wskazówką. Kontrola jakości powinna zawierać zwykłą automatyzację, niepodpisane deklaracje AI i błędne poświadczenia, aby nie pomylić tych kategorii.
