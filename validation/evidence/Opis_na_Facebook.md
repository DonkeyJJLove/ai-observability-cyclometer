# Proces tropiący proces. Obserwacja metalogiki w działającym systemie

Udostępniłem AI Observability Cyclometer — lokalny system obserwowalności, który porządkuje ślady działania procesów z AI, wiąże je z komponentami i pozwala lokalnemu Bielikowi pracować na sprawdzalnych dowodach. Repozytorium zawiera kod, badania, historię nieudanych prób oraz obszerną dokumentację z diagramami. Założenie jest konkretne: przewagę obrony budujemy przez warunki obserwacji i strukturę danych dostępnych analitykowi.

Model o ograniczonych zasobach potrzebuje dobrego dostępu do informacji rozstrzygających. Jeżeli w zwykłym logu dwa różne przebiegi wyglądają identycznie, większa moc obliczeniowa sama nie odtworzy brakującego pomiaru z pewnością. Obserwator umieszczony przy granicy wykonania może zarejestrować, do którego komponentu skierowano żądanie, jaki ślad połączył kolejne działania i skąd pochodzi konkretne zdarzenie. W takim układzie o możliwości rozstrzygnięcia decyduje również to, co system pozwala zobaczyć.

Tak rozumiem tutaj śledzenie metalogiki. Badamy relacje między zdarzeniami: następstwo, odstępy czasu, przejścia między komponentami, deklarowane związki rodzica i dziecka, powtarzalność oraz zmiany tych właściwości. Z takich obserwacji odtwarzamy dostępny przebieg działania. Ukryty proces ujawnia część swojej struktury przez to, jakie ślady pozostawia w otoczeniu. Zakres wniosku kończy się tam, gdzie kończą się wiarygodne obserwacje.

Cyklometr opisuje powtarzalne układy przejść i wskazuje niespójności relacji. Warstwa percepcji zestawia treść zdarzenia z jego pochodzeniem i kontekstem, tworząc ramy semantyczne. Są one określoną strukturą pól, a nie swobodnym streszczeniem. Ten sam komunikat, występujący po innym poprzedniku, z innym rodzicem albo innym stanem weryfikacji, może mieć inne znaczenie dla dalszej analizy.

Dane otrzymują też sprawdzalne powiązania. Magazyn chroni integralność historii, a skonfigurowane poświadczenia producentów pozwalają odróżnić zweryfikowane pochodzenie od deklaracji wpisanej w treść logu. Lokalny pośrednik zapisuje wybór trasy i odebraną odpowiedź. SBOM wnosi deklarowany inwentarz komponentów oraz zależności. Metałańcuch wiąże wersję tego inwentarza i wynik analizy z konkretnymi artefaktami. Każda z tych warstw odpowiada na inne pytanie; integralność zapisu nie ustanawia prawdziwości dowolnej treści.

Predykcja dotyczy przewidywalności reprezentacji kolejnych obserwacji. System najpierw przewiduje następną ramę na podstawie wcześniejszej historii, następnie odczytuje bieżące zdarzenie i sprawdza, czy przewidywanie było trafne. Potwierdzone powtórzenie może przedstawić modelowi krócej. Nowość, rozbieżność, problem z pochodzeniem oraz dowody potrzebne do rozstrzygnięcia zachowują pełne szczegóły. Nadal odczytywany i sprawdzany jest każdy pozyskany rekord. Oszczędność dotyczy kontekstu modelu, a nie udawania, że niewidziane zdarzenie było bezpieczne.

Bielik otrzymuje tak przygotowany materiał i może poprosić o dalszy fragment znanego śladu, sesję, historię aktora lub aktywność komponentu. Odczyty mają określony zakres i budżet. Końcowa decyzja wskazuje zdarzenie, wykonawcę, komponent, ślad i stan pochodzenia. Oddzielny walidator sprawdza zgodność tych pól z cytowanym dowodem. Model korzysta przy tym z wyników systemowej weryfikacji; poprawna odpowiedź nie oznacza samodzielnego rozpoznania autorstwa AI bez instrumentacji.

Badanie strukturalne objęło 1728 wykonań skończonego modelu. W określonym zakresie zwykłe logi pozostawiały różne wykonania nierozróżnialne, natomiast dodatkowe uwierzytelnione obserwacje pozwalały odzyskać zadeklarowane odpowiedzi. Jest to warunkowa przewaga informacyjna. Równie kompletny i wiarygodny konwencjonalny tracing dostarczał tej samej informacji. Metawskaźnik wyliczony wyłącznie z ubogiego zapisu nie stworzy pomiaru, którego w nim zabrakło.

Osobno sprawdziliśmy działający układ z rzeczywistym lokalnym Bielikiem. Trzy pary analiz — poświadczona aktywność AI, automatyzacja i niezweryfikowane deklaracje AI — obejmowały łącznie 70 kontrolowanych rekordów. Pełny kontekst zużył 18 610 tokenów wejściowych, a wariant predykcyjny 14 659. To 3951 tokenów mniej, czyli 21,23% redukcji w agregacie. Każde z sześciu ramion przedstawiło poprawną punktowaną decyzję śledzenia. Wynik dotyczy tych par; nie jest pomiarem oszczędności energii, całego kosztu badań ani szybkości obrony wobec przeciwnika.

Aktywna analiza rzeczywiście pozyskała trzy nowe zdarzenia i wykorzystała jedno z nich w poprawnej punktowanej decyzji. Cała kwalifikacja obejmowała 13 wywołań modeli, z pełnym rejestrem użycia i bez ponowień. Zamrożona wersja 0.1.1 przeszła 17 wymaganych bramek. Tam, gdzie kontrolne dane nie dawały potwierdzonej redundancji, mechanizm zachował wszystkie szczegóły i nie wykazał redukcji bajtowego rozmiaru kontekstu. Zachowanie informacji ma pierwszeństwo przed atrakcyjnym procentem.

Praktyczne zastosowanie to nadzór nad własnymi instrumentowanymi agentami i usługami: odtworzenie przejścia przez komponenty, ustalenie granic konkretnego śladu, wskazanie brakującego rodzica albo niespójnego powiązania i skierowanie analityka do potrzebnego fragmentu historii. Powtarzalna aktywność zajmuje mniej miejsca w jego kontekście, a odstępstwo otrzymuje pełniejszą reprezentację. W tej mikroskali proces tropi proces po dostępnych relacjach i różnicach między zdarzeniami.

Obecna wersja wspiera obserwację i decyzję operatora. Pomiar opóźnień, niezależne dane terenowe, porównanie z dobrze przygotowaną analizą deterministyczną i prostszą kompresją oraz skuteczność automatycznej prewencji pozostają kolejnymi etapami. Nie przeprowadzono też niezależnego rankingu zdolności dwóch użytych modeli. Udowodniona asymetria informacji nie jest ogólną gwarancją pokonania silniejszego wrogiego AI.

Historia jest jawna także po publikacji. Pierwsze dodatkowe CI na Windows ujawniło problem dostarczania odpowiedzi przy przeciążeniu proxy. Po scaleniu wersja 0.1.2 przeszła wszystkie cztery warianty CI — Windows i Ubuntu, Python 3.11 i 3.13 — obejmujące po 108 testów; na Windows w każdym wariancie 107 zaliczono, a jeden test POSIX celowo pominięto. PR #1 został scalony do głównej gałęzi, a wersję utrzymaniową 0.1.2 zainstalowano i sprawdzono również na MOON. Wynik 17/17 bramek i 21,23% oszczędności tokenów pozostaje przypisany do zamrożenia wersji 0.1.1. Nowa kwalifikacja modelowa ma status NOT_RUN; wcześniejszego wyniku nie przypisujemy automatycznie zmienionemu kodowi.

Najciekawszy rezultat tej pracy to sprawdzalny sposób przygotowania obserwacji dla analityka o ograniczonych zasobach. Dodatkowe pomiary tworzą rozróżnienia, struktura relacji nadaje im kontekst, a kontrolowana redukcja powtórzeń pozwala oszczędniej przekazać je modelowi. Pies tropiący dostaje czytelny ślad. Każdy wskazany trop można odnieść do konkretnego zdarzenia i sprawdzić, co rzeczywiście uprawnia do wniosku.

## Repozytorium i materiały

Projekt: https://github.com/DonkeyJJLove/ai-observability-cyclometer

Mechanizmy i diagramy: https://github.com/DonkeyJJLove/ai-observability-cyclometer/blob/main/validation/evidence/Mechanizmy_obserwacji_i_powstawanie_przewagi.md

Raport i wyniki kwalifikacji: https://github.com/DonkeyJJLove/ai-observability-cyclometer/blob/main/validation/evidence/README.md

Poprawka i jej status: https://github.com/DonkeyJJLove/ai-observability-cyclometer/pull/1

CI poprawki: https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49170565173
