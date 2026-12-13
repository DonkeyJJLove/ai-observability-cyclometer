# Wydanie 0.1.1 — wyniki, zakres i historia

**Decyzja kwalifikacyjna: PASS, 17 z 17 wymaganych bramek.** Pierwszy formalny przebieg protokołu `aioc-conditional-observability-v2` zakończył się 13 grudnia 2026 r. na MOON, od 22:03:13 do 22:04:02 czasu polskiego. Identyfikator przebiegu: `6f6c91fb3d0c496095bfaa22de933ddc`. Obowiązują warunki i ograniczenia [zamrożonego protokołu](../../PRODUCT_RELEASE_GATES.json), a szczegółową decyzję zachowuje niezmieniony [public-summary.json](current/public-summary.json).

Opis mechanizmu znajduje się w tekście [Proces tropiący proces](Proces_tropiacy_proces.md). Poniższy raport podaje wyniki, które można mu przypisać, oraz kierunki dalszych badań.

## Co zostało sprawdzone

| Obszar | Wynik | Dowód |
| --- | --- | --- |
| Formalna kwalifikacja | 17/17 bramek PASS; wszystkie 11 kontroli działania PASS | [Podsumowanie](current/public-summary.json) |
| Skończony model strukturalny v2 | 1728/1728 zadeklarowanych wykonań; horyzont czterech żądań | [Certyfikat](current/structural-proof.json) |
| Model rozwojowy struktury | 96/96 wykonań | [Wynik rozwojowy](current/structural-development.json) |
| Rzeczywiste modele lokalne | 4 wywołania obserwowanego modelu i 9 wywołań Bielika; 13/13 pokwitowań z pełnym pomiarem tokenów | [Pokwitowania](current/public-summary.json) |
| Aktywna obserwacja | 3 nowe zdarzenia; 1 poprawna decyzja śledzenia dotycząca nowego zdarzenia | `checks.active_analysis` w podsumowaniu |
| Porównanie kontekstu | 3 kompletne pary; poprawna punktowana decyzja w każdym z 6 ramion | `comparison.pairs` w podsumowaniu |
| Tokeny wejściowe w parach | 18 610 → 14 659; o 3951 mniej, czyli 21,230521% | `comparison` w podsumowaniu |
| Testy Linux | 106 zaliczonych | [Log](current/linux-unit-tests.txt) |
| Testy Windows | 106 uruchomionych: 105 zaliczonych, 1 oczekiwane pominięcie kontroli POSIX | [Log](current/native-unit-tests.txt) |
| Zgodność opublikowanych źródeł z próbą | 40/40 skrótów z zamrożenia zgodnych | [Zamrożenie](current/source-freeze.json) i [weryfikacja](current/source-freeze-verification.json) |

Kontrole działania obejmowały prywatny stan i uprawnienia Windows, odczyt dopisywanych logów, restart magazynu, uwierzytelnione API, rzeczywiste działania lokalnego modelu, przypadki kontrolne, proxy z markerami, aktywne odczyty, wiązanie spraw i deklaracji komponentów w łańcuchu oraz zatrzymywanie usług. Zestaw testowy i kwalifikacja natywna mają różne role; sam wynik testów jednostkowych nie dopuszczał wydania.

## Porównanie z rzeczywistym Bielikiem

| Przypadek | Rekordy | Pełny kontekst: tokeny | Kontekst predykcyjny: tokeny | Poprawne punktowane decyzje: pełny / predykcyjny |
| --- | ---: | ---: | ---: | ---: |
| Uwierzytelnione działania instrumentowanego AI | 24 | 6871 | 5549 | 1 / 1 |
| Uwierzytelniona automatyzacja | 24 | 6078 | 4758 | 1 / 1 |
| Niepodpisana i fałszywie poświadczona deklaracja AI | 22 | 5661 | 4352 | 1 / 1 |
| Łącznie | 70 | 18 610 | 14 659 | 3 / 3 |

Próg 20% dotyczy sumy tokenów w porównywanych ramionach. Pierwsza para osobno osiąga mniejszą redukcję. Każda para korzysta z tych samych zdarzeń, granicy sekwencji, inwentarza, konfiguracji zaufania i parametrów modelu. Kolejność ramion była ustalona przed wywołaniami i zmieniała się między przypadkami. W porównywanych ramionach nie wykonywano dodatkowych odczytów; aktywna analiza ma osobny wynik i koszt.

Sprawdzano dokładną krotkę: zdarzenie, aktor, komponent, ślad, pochodzenie i stan weryfikacji. Jeden niepoprawny element odrzucał cały zestaw. W obu wariantach każdego przypadku model przedstawił co najmniej jedną poprawną krotkę dotyczącą zadeklarowanych dowodów działań. W przypadku AI ramiona wybrały różne poprawne zdarzenia. Wynik nie oznacza identyczności dowolnych wypowiedzi modelu, identycznego wyboru zdarzenia ani statystycznie dowiedzionej niegorszości w populacji.

Nie wystąpiło fałszywe potwierdzenie `verified_ai_activity` w ocenianych kontrolach. To wynik tych kontroli, a nie oszacowanie zerowego odsetka fałszywych alarmów w rzeczywistych środowiskach. Korpus zawiera 70 kontrolowanych rekordów, w tym powtarzalne obserwacje usług i rzeczywiście wykonane działania. Nie jest dużym zbiorem niezależnych incydentów.

W kontrolach bez potwierdzonej powtarzalności zachowano pełne dane: 16/16 zdarzeń kontroli nowości i 12/12 rzeczywistych zmiennych zdarzeń. Redukcja wyniosła tam 0%, zgodnie z mechanizmem powrotu do pełnego kontekstu. Oszczędność zależy od struktury strumienia; nie jest stałą własnością dowolnego zestawu logów.

Cały formalny przebieg zużył według pokwitowań 45 091 tokenów wejściowych i 2961 wyjściowych, łącznie 48 052. Obejmował 13 wywołań, bez ponowień, brakujących pomiarów i nieudanych wywołań HTTP. Redukcja 21,23% dotyczy wyłącznie sparowanego porównania 18 610 do 14 659. Nie jest oszczędnością całego przebiegu, energii, pamięci GPU ani pełnego kosztu obrony.

## Znaczenie dowodu strukturalnego

Certyfikat rozróżnia trzy kanały. Zwykły zapis `O0` zachowuje tylko jawnie określone pola; `O1` dodaje uwierzytelnione obserwacje i relacje; `O2` jest konwencjonalnym tracingiem z równoważnym zakresem informacji i zaufania. W 1728 wykonaniach `O0` tworzy trzy klasy nierozróżnialności, a w każdej występują różne prawidłowe odpowiedzi na zadeklarowane pytania. Żaden analityk ograniczony do tego kanału nie może jednoznacznie odzyskać każdej takiej odpowiedzi wyłącznie mocą obliczeń.

`O1` rozróżnia wymagane relacje w całym zadeklarowanym modelu. `O2` odzyskuje te same odpowiedzi. Jest to warunkowa przewaga informacyjna nad uboższym kanałem, przy założeniu poprawności instrumentacji, ochrony kluczy i przyjętych granic obserwacji. Nie wykazano przewagi informacyjnej nad równie kompletnym tracingiem. Certyfikat nie ustala globalnej siły Bielika względem innego modelu ani skuteczności wykrywania dowolnego wrogiego AI.

Rozwojowy horyzont dwóch żądań i formalny horyzont czterech żądań mają odrębne pełne wykonania. Nowy horyzont czterech żądań jest także rozłączny z wycofanym horyzontem trzech żądań z v1. Współdzielą jednak semantykę generatora i krótsze prefiksy. Nie stanowi to zewnętrznej replikacji ani niezależności statystycznej danych terenowych.

## Co zmieniło się podczas rozwoju

Wersja 0.1.0 nie przeszła kwalifikacji. Jej wynik nadal ma status FAIL i 11/17 zaliczonych bramek. Oszczędność 23,36% nie wystarczyła: aktywna ocena cytowała nowe dane w ustaleniu, lecz punktowana krotka wskazywała starsze zdarzenie; w kontroli automatyzacji ustalenia cytowały numery sekwencji zamiast identyfikatorów. Oryginalny wynik, protokół, zamrożenie i źródła są zachowane w [historii v1](history/v1/README.md).

Wycofane dane v1 wykorzystano wyłącznie do rozwoju 0.1.1. Kolejne wyniki pozostają jawne:

| Próba rozwojowa | Wywołania | Poprawne analizy | Wynik i przyczyna |
| --- | ---: | ---: | --- |
| [001](current/development-regression-v2-001.json) | 9 | 3/7 | FAIL: pomylenie atrybucji zachowania z pochodzeniem zdarzenia; utworzenie dwóch pustych plików WAL przy odczycie SQLite |
| [002](current/development-regression-v2-002.json) | 0 | 0/7 | FAIL przed modelami: kontrola właściciela odmówiła zmiany katalogu utworzonego przez helper |
| [003](current/development-regression-v2-003.json) | 9 | 5/7 | FAIL: wybór zdarzeń tła i błędne pochodzenie w kontroli automatyzacji |
| [004](current/development-regression-v2-004.json) | 9 | 5/7 | FAIL: deklaracja AI z atrybutów pomylona z pochodzeniem w obu kontrolach fałszywego twierdzenia |
| [005](current/public-development-summary.json) | 9 | 7/7 | PASS rozwojowy; nie zastępuje nowej kwalifikacji |

Końcowy interfejs jawnie wskazuje zakres śledzenia na podstawie pozyskanych zdarzeń i przedstawia pochodzenie w czytelnej mapie odkodowanej z tego samego kontekstu. Mapa podaje dwa oceniane pola jako istniejące wyniki systemowej weryfikacji; model ma je poprawnie wykorzystać. Nie wykonuje samodzielnej weryfikacji HMAC ani nie rozstrzyga autorstwa bez instrumentacji. Pozostałe wartości krotki nadal odczytuje ze zdarzenia, a niezależny weryfikator sprawdza całość względem surowych pozyskanych rekordów. Wszystkie 17 kryteriów i punktacja pozostały bez zmian. Formalny v2 otrzymał świeży stan, nowe identyfikatory i nowo wykonane działania.

Pełny [rejestr przygotowań](current/external-development-disclosure.json) obejmuje 56 wcześniejszych prób, w tym 13 wywołań wycofanej kwalifikacji v1. Dla dwóch dawnych prób pomiar tokenów pozostaje nieznany. Nie zastąpiono go zerem. Rejestr podaje 239 700 zmierzonych tokenów wejściowych i 13 469 wyjściowych; są to wartości znane, nie pełne oszacowanie całego rozwoju. Wyniki te nie wchodzą do mianownika oszczędności formalnego v2.

## Środowisko i odtwarzanie

Bielik-11B-v3.2-Instruct Q8 działał lokalnie, z kontekstem 8192, temperaturą 0 i limitem 512 tokenów odpowiedzi. Dedykowany serwer używał `--no-jinja --chat-template chatml --reasoning-format none`, a żądania wymuszały statyczny schemat JSON. Zmiana renderowania była wykonana i ujawniona przed zamrożeniem; nie deklarujemy identyczności z domyślnym promptem modelu. [Profil](current/runtime-profile.json) zachowuje skróty lokalnych artefaktów i szablonu, a [kontrola](current/runtime-profile-verification.json) potwierdza stabilność profilu w formalnej próbie. To lokalny zapis identyfikacji, nie niezależne zdalne poświadczenie ani ranking modeli.

Polecenia odtworzenia opisują [instrukcja uruchomienia](../../README.md#szybkie-uruchomienie), [obsługa](../../docs/OPERATIONS.md) i [dowód](../../docs/STRUCTURAL_ADVANTAGE.md). Zwykłe CI sprawdza kod, instalację i model strukturalny rozwojowy; nie uruchamia lokalnych modeli z MOON. Natywna kwalifikacja wymaga własnych lokalnych serwerów i nowego prywatnego katalogu. Publiczne wyniki mają hashe źródeł, protokołu, żądań, odpowiedzi i artefaktów. Prywatne klucze, tokeny, bazy oraz surowe payloady modeli pozostają poza repozytorium. Publiczny zestaw nie zastępuje dostępu do prywatnych oryginałów podczas pełnego audytu przebiegu.

## Ocena znaczenia i dalsze badania

Osiągnięty wynik uzasadnia udostępnienie wersji o opisanym zakresie. Nie wystarcza do ogłoszenia fundamentalnego przełomu ani uniwersalnej przewagi nad silniejszym AI. Wykazano konkretny mechanizm: dodatkowa wiarygodna obserwacja usuwa zadeklarowaną nierozróżnialność, a odpowiednio przedstawione relacje pozwalają lokalnemu analitykowi poprawnie śledzić działania przy mniejszym zużyciu kontekstu na badanym korpusie. Pełny konwencjonalny tracing pozostaje informacyjnie równoważnym punktem odniesienia.

Najbliższy etap powinien objąć niezależne źródła logów, nieznane wcześniej przebiegi i zmiany obciążenia. Trzeba mierzyć odsetki błędów, odmowy rozstrzygnięcia i reakcję na utratę obserwacji oraz dryf, z odpowiednią liczebnością danych. Oddzielny pomiar powinien objąć czas od zdarzenia do użytecznego ustalenia, kolejki i pełny koszt przetwarzania. Korzyść względem zwykłej bezstratnej deduplikacji oraz udział samego LLM wymagają porównania przy równoważnej informacji i silnych wariantach deterministycznych. Rozszerzenie na wiele hostów wymaga zbadania ciągłości śladów, synchronizacji i granic zaufania. Automatyczna prewencja pozostaje dalszym kierunkiem; obecna wersja obserwuje, śledzi i wspiera nadzór operatora.

Materiały generowane po kwalifikacji są przeglądane osobno. Przegląd integracyjny i przegląd przez dodatkowych agentów nie są niezależną zewnętrzną replikacją. Warunki użycia określa [LICENSE](../../LICENSE).
