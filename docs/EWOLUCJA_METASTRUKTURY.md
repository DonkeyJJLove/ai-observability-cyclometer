# Ewolucja metastruktury obserwatora

## Cel i granica twierdzenia

Ten dokument określa metodę wykonania kolejnego badania, a nie ogłasza uzyskanej przewagi. Uzupełnia [model pojedynku operacyjnego](OPERACYJNY_POJEDYNEK.md) i [metaprompt badań adaptacyjnych](METAPROMPT_BADAN_ADAPTACYJNYCH.md). Dotyczy obserwatora własnego, syntetycznego przepływu pracy. Generator obciążenia korzysta z typowanych, ograniczonych operacji. Metoda nie wymaga exploitów, skanowania, dowolnego wykonywania poleceń ani działań na zewnętrznych systemach.

Metastruktura oznacza tutaj wersjonowaną reprezentację encji, relacji, wzorców i ich wystąpień, wraz z pamięcią potrzebną do aktualizacji. Ma zmniejszać koszt uzyskania poprawnej, terminowej decyzji. Możliwa przewaga słabszego obliczeniowo analizatora wynikałaby z korzystniejszego dostępu do informacji i organizacji pracy całego układu. Nie wynika automatycznie z krótszego tekstu, większej liczby zapisanych relacji ani samego upływu czasu.

Rozdzielamy trzy twierdzenia: zachowanie zdefiniowanych decyzji deterministycznych, obniżenie określonego kosztu oraz poprawę wyniku operacyjnego. Każde wymaga własnego dowodu. Reprezentacja może zachować informacje i jednocześnie zwiększyć opóźnienie. Może także zmniejszyć liczbę tokenów, a pogorszyć odpowiedzi modelu. Wynik negatywny pozostaje prawidłowym wynikiem badania.

## Warunek decyzyjnej wystarczalności

Niech \(E\) oznacza uporządkowany prefiks rzeczywiście pozyskanych obserwacji, zamknięty na ustalonej granicy. Nie jest to prywatna prawda scorera ani przyszły przebieg. Niech \(M_\theta(E)\) będzie metastrukturą w wersji \(\theta\), a \(R_\theta(E)\) kompletem reszt: wartości, identyfikatorów i odwołań potrzebnych poza wspólnymi wzorcami. Dla jawnie określonej funkcji deterministycznej \(d\) wymagamy:

\[
d(E)=d'_\theta\bigl(M_\theta(E),R_\theta(E)\bigr).
\]

Równość obowiązuje wyłącznie w zadeklarowanej dziedzinie i przy wymienionych założeniach: zgodnym schemacie, kolejności, granicy snapshotu, dostępności wymaganych reszt, niezmienionych zasadach zaufania i poprawnym dekoderze. Funkcja może rozstrzygać zgodność wersji, kompletność wymaganych dowodów lub dopuszczalność operacji według konkretnej polityki. Musi mieć także jawny wynik braku rozstrzygnięcia. Brak danych nie staje się zgodą.

Wystarczającą konstrukcją jest dokładna rekonstrukcja \(D_\theta(M_\theta(E),R_\theta(E))=E\), po której wykonujemy dotychczasowe \(d\). Dowodzi ona zachowania wyniku, lecz może nadal wymagać pełnego odtworzenia i przeliczenia danych. Szybsze \(d'_\theta\) wymaga osobnego uzasadnienia, przykładowo przez utrzymywanie poprawnych agregatów dla zadeklarowanych zapytań. Jeśli dwa prefiksy mają identyczną reprezentację, lecz odmienne wymagane decyzje, reprezentacja jest niewystarczająca: trzeba zachować dodatkową różnicę albo odmówić certyfikacji.

Dowód nie obejmuje dowolnego LLM, jego sformułowań, rozumowania ani wszystkich możliwych pytań. Nie wytwarza też nowej informacji o nieobserwowanym zdarzeniu. Oszacowanie na podstawie pamięci pozostaje oszacowaniem, dopóki brakujący fakt nie zostanie pozyskany. Prawdziwość obserwacji i trafność polityki są dodatkowymi założeniami, odrębnymi od wierności reprezentacji.

Dla ustalonej serializacji można również wykazać warunkową oszczędność rozmiaru. Łączny rozmiar reprezentacji wynosi sumę bajtów słownika wzorców, wszystkich indeksów wystąpień, reszt oraz metadanych. Dopiero nierówność tej sumy względem identycznie zdefiniowanego rozmiaru odniesienia dowodzi oszczędności bajtów. Wspólnie przechowywanego surowego dziennika nie uznajemy przez to za usunięty. Analogiczny dowód liczby operacji wymaga jawnego modelu kosztu i granic liczby aktualizowanych zależności. Nie dowodzi to krótszego czasu ściennego, mniejszej liczby tokenów konkretnego tokenizatora ani niższego kosztu GPU; te wielkości mierzymy osobno.

## Sześć metod rozwoju

### 1. Trwała pamięć z jawnym pochodzeniem

Pamięć powinna przechowywać słownik wzorców, statystyki przejść, mapy identyfikatorów, stan zależności oraz granicę przetworzonego dziennika. Każda aktualizacja zapisuje wersję wejścia, poprzedni stan i zakres zmienionych danych. Prognozę utrwalamy przed otrzymaniem nowej obserwacji; dopiero później oceniamy ją i aktualizujemy pamięć. Wagi LLM pozostają stałe, o ile osobny eksperyment nie przewiduje inaczej.

Checkpoint obejmuje schemat, dekoder, konfigurację zaufania, politykę wygaszania oraz powiązanie ze źródłami. Restart musi odtworzyć ten sam stan lub wymusić odbudowę. Sam hash służy wykrywaniu zmian względem zobowiązania; nie dowodzi autentyczności nieznanego źródła. Kontrola dostępu i model zaufania muszą być opisane oddzielnie.

Każde ramię ma własną pamięć. Nie przenosimy między nimi odpowiedzi scorera, seedów, ukrytych etykiet ani wyników późniejszego ramienia. Wyparcie danych ze względu na limit pamięci oznacza ograniczenie dostępnych gwarancji; nie wolno zachować deklaracji pełnego pokrycia po usunięciu wymaganych reszt.

### 2. Typowane mapowanie encji i relacji

Rozdzielamy rolę strukturalną od tożsamości wystąpienia. Dwie operacje mogą mieć ten sam wzorzec „wykonawca zapisuje wynik”, ale nadal dotyczą różnych tenantów, zasobów, wersji i uprawnień. Typowany graf musi zachować te rozróżnienia przez jednoznaczne mapowanie do źródłowych identyfikatorów i kolejności zdarzeń.

Identyfikatory można przenieść ze wspólnej ramki do tabeli wystąpień; nie można ich bezpowrotnie usunąć. Każdy element odpowiedzi wskazuje konkretne dowody. Status pochodzenia pozostaje przypisany do właściwego zdarzenia i wersji konfiguracji zaufania. Wspólna nazwa aktora nie scala różnych źródeł, a niezweryfikowane pochodzenie pozostaje niezweryfikowane po kanonizacji.

Sprawdzamy przemianowanie identyfikatorów przy zachowaniu bijekcji oraz rozdzielenie podobnych, ale różnych encji. Relacja zadeklarowana przez nadawcę nie jest automatycznie dowodem użycia danych. Mapa powinna odróżniać deklarowanego rodzica, zaobserwowane przekazanie i skutek potwierdzony przez wykonanie. Zapobiega to utożsamieniu osiągalności w grafie z rzeczywistym wpływem.

### 3. Dokładne grupowanie wzorców i reszty

Dokładne grupowanie ilorazowe zastępuje powtarzające się struktury jednym wzorcem i odrębnymi wystąpieniami. Relacja równoważności musi być zdefiniowana przed oceną. Każde pole usunięte z reprezentanta pozostaje w resztach, jeśli jest potrzebne do rekonstrukcji lub zadeklarowanej decyzji. Obejmuje to tożsamość, czas, wersję, kolejność i pochodzenie.

Zaokrąglanie czasów, koszyki wartości i podobieństwo językowe nie są dokładną równością. Mogą stanowić osobne mechanizmy przybliżone, lecz nie otrzymują gwarancji bezstratności bez dodatkowych warunków. Skrót pomaga znaleźć kandydata na wspólną ramkę; o równości powinny rozstrzygać kanoniczne dane, a nie wyłącznie zgodność skrótów.

Uszczegółowienie dzieli klasę na podklasy, gdy wcześniejsza abstrakcja nie wystarcza do decyzji. Zwiększenie liczby klas może być poprawną adaptacją, choć zwiększa kontekst. Mniejsza liczba klas nie jest samodzielnym celem. Przy \(n\) wystąpieniach i \(k\) wzorcach trzeba policzyć koszt słownika, wszystkich odwołań, reszt i weryfikacji; samo \(k<n\) nie dowodzi oszczędności.

### 4. Aktualizacje przyrostowe zamiast pełnej odbudowy

Nowa obserwacja powinna aktualizować tylko zależne elementy, jeśli można wiarygodnie ustalić ten zakres. Potrzebne są wersje, niezmienniki indeksów i jawna obsługa duplikatów, spóźnionych zdarzeń, usunięć oraz korekt. Operacja jest idempotentna względem identyfikatora wejścia, a stan zawiera potwierdzoną granicę przetworzenia.

Zmiana rodzica może unieważnić potomne wyliczenia. Gdy zakresu unieważnienia nie da się ustalić, wykonujemy pełną odbudowę właściwego snapshotu. Przed decyzją prowadzącą do commit sprawdzamy, czy reprezentacja odpowiada wymaganej wersji źródła. Spójność po fakcie nie naprawia decyzji podjętej na nieaktualnych danych.

Kontrolą jest niezależna pełna rekonstrukcja tego samego wejścia. Porównujemy stan i wyniki deterministyczne, nie tylko liczbę węzłów. Koszty utrzymania indeksów, wykrywania zmian i okresowych odbudów obciążają metodę przyrostową. Krótki epizod może zakończyć się przed amortyzacją przygotowania pamięci; taki wynik należy ujawnić.

### 5. Adaptacyjne odczyty według wartości i kosztu

Obserwator wybiera kolejny dozwolony odczyt na podstawie oczekiwanej redukcji niepewności istotnej dla decyzji i kosztu pozyskania. Estymator korzysta z przeszłych dostępnych danych, a nie z prywatnej odpowiedzi scenariusza. Fakty obowiązkowe dla decyzji mają pierwszeństwo przed rankingiem ekonomicznym. Budżet i lista dostępnych zasobów pozostają stałe.

Każdy wybór zapisuje dostępne alternatywy, przewidywaną wartość, koszt i późniejszy wynik. Ocenie podlegają również odczyty nieprzydatne, puste, spóźnione i zakończone błędem. Brak budżetu prowadzi do jawnego ograniczenia decyzji lub eskalacji, z uwzględnieniem wpływu na poprawne operacje.

Pominięcie pełnego odczytu wymaga wiarygodnej informacji, że interesujący stan nie zmienił się, albo osobno opisanej aproksymacji. Jeśli nowość jest widoczna dopiero w pominiętym polu, obserwator nie może zagwarantować jej wykrycia. Potrzebny jest pełny odczyt lub niezależny, objęty modelem zaufania sygnał zmiany. Koszt takiego monitora także należy policzyć.

### 6. Uszczegółowienie i wycofanie przy nowości lub dryfie

Nowy schemat, nieznane źródło, zmiana konfiguracji zaufania, niespójna wersja, brak rodzica i nieoczekiwane przejście uruchamiają pełny odczyt odpowiedniego zakresu. Jeżeli nie można bezpiecznie wyznaczyć granicy, zakres rozszerzamy do całego dopuszczonego snapshotu. Nie zastępujemy nowej wartości podobnym reprezentantem tylko dlatego, że pasuje do wcześniejszego wzorca.

Po wykryciu różnicy obserwator może podzielić klasę, unieważnić przewidywania i odbudować zależności. Jeśli kontrola wystarczalności zawodzi, wraca do ostatniej zatwierdzonej wersji reprezentacji lub pełnego przetwarzania. Wycofanie pamięci nie cofa świata: trzeba ponownie przetworzyć dziennik od jej granicy do stanu bieżącego.

Wstrzymanie operacji ma ograniczony zakres i termin. Liczymy koszt pełnego odczytu, odbudowy, eskalacji oraz opóźnienia poprawnych działań. Dryf może czasowo zmniejszyć przewagę. Automatyczna adaptacja nie ma uprawnień do poluzowania polityki, zmiany kryterium sukcesu ani zwiększenia budżetu.

## Konkretny model metawarstw i wyboru obserwacji

Rozdzielamy pięć warstw. L0 to niezmienny dziennik pozyskanych zdarzeń i pochodzenia. L1 zawiera typowane encje, ich wersje i rzeczywiste zmiany. L2 opisuje relacje kolejności, zależności i przekazania danych. L3 grupuje powtarzalne motywy oraz ich odrębne wystąpienia. L4 utrzymuje zbiór nadal zgodnych z obserwacjami interpretacji operacyjnych, potrzebne fakty i koszt ich uzyskania. Statystyki skuteczności wyboru odczytu oraz stan przejść należą do wersjonowanej pamięci obserwatora. Numer warstwy nie jest miarą inteligencji ani samodzielną gwarancją lepszego wyniku.

Cyklometr porównuje układy relacji i ich zmiany. Wspólny motyw można rozpoznać po rolach i typach przejść, lecz instancja zachowuje mapowanie do konkretnych encji, czasów i wersji. Przykładowo „odczyt → praca → zapis” może mieć wspólny szkielet, a różnica pomiędzy wersją odczytaną i wersją wymaganą w punkcie zapisu nadal rozstrzygać o dopuszczalności. Szkielet oszczędza powtarzany opis; reszta zawiera różnicę, której nie wolno zgubić. Właśnie na takim rozdzieleniu należy mierzyć korzyść przy danych, których wszystkie bajty nie są identyczne.

Dla skończonego, jawnie opisanego modelu można utrzymywać zbiór hipotez zgodnych z dostępnymi pomiarami. Nowy pomiar usuwa hipotezy sprzeczne z tym pomiarem. Jeśli wszystkie pozostałe hipotezy dają tę samą decyzję według zadeklarowanej polityki, decyzja jest ustalona względem tego modelu. Jeśli zawierają różne decyzje, obserwator ma wskazać brakujący fakt albo brak rozstrzygnięcia. Nie wolno zakładać, że prawdziwy świat znajduje się w katalogu hipotez bez sprawdzania modelu i obsługi nowości.

Wybór odczytu może używać rozwojowego oszacowania: oczekiwana redukcja niezgodności decyzji podzielona przez koszt odczytu, z uwzględnieniem pozostałego czasu. Dwie obserwacje o tej samej entropii mogą mieć inną wartość dla konkretnego niezmiennika, dlatego optymalizujemy rozstrzygnięcie zadania, nie samo zmniejszenie liczby hipotez. Estymator musi mieć jawny zakres danych i niepewność. Niewidziana sytuacja nie dziedziczy wysokiej pewności tylko z podobieństwa motywu.

Wykonawcza pętla ma następującą kolejność:

1. Zamknij prefiks źródłowy, sprawdź tożsamość, wersje i pochodzenie; zachowaj dane w L0.
2. Wylicz zmiany encji i zależności. Zastosuj wyłącznie transformacje objęte kontraktem rekonstrukcji lub wystarczalności decyzji.
3. Przed następną obserwacją zapisz prognozę i bieżący stan pamięci. Osobno zaznacz przewidywany fakt i fakt już zmierzony.
4. Sprawdź, czy dostępne dane rozstrzygają wymaganą decyzję. W przeciwnym razie wybierz dozwolony odczyt o najwyższej oszacowanej wartości, który mieści się w budżecie i terminie.
5. Po otrzymaniu odczytu sprawdź nowość. Niezgodność uruchamia uszczegółowienie lub pełne przetwarzanie, a nie automatyczną zgodę na podstawie prognozy.
6. Wydaj ograniczoną kandydaturę reakcji wraz z konkretnymi dowodami. Odrębny walidator wiąże ją z aktualną wersją i zakresem.
7. Po zamknięciu wyniku zaktualizuj pamięć wyłącznie dopuszczoną informacją zwrotną. Zapisz koszt każdego kroku i ewentualnego wycofania.

Kandydatami na następną wersję są konkretne zmiany: przeniesienie powtarzalnego szkieletu do słownika, rozdzielenie zbyt szerokiej klasy, dodanie indeksu zależności, przebudowa agregatu przyrostowego, zmiana rankingu odczytów lub polityki wygaszania pamięci. Każdy kandydat wskazuje, który koszt ma zmniejszyć i który kontrakt zachowuje. Generowanie kandydatów odbywa się na danych rozwojowych; ich przyjmowanie podlega poniższemu niezależnemu sprawdzeniu.

## Co już istnieje, a co dopiero trzeba zbudować

Etap opisany w [dokumencie o pamięci i terminie reakcji](PAMIEC_I_TERMIN_REAKCJI.md) ma osobną implementację eksperymentalną: trwałe checkpointy, typowane struktury z kompletem wartości, benchmark rozwoju i niezależny weryfikator. Nie zastępuje on dotychczasowej percepcji aplikacji. Obecna pamięć wpływa na prognozy motywów, a samowystarczalny format wiadomości pozostaje taki sam jak w równie informacyjnym koderze bez historii. Nie przypisujemy więc tej pamięci dodatkowej przewagi bajtowej.

W [obecnej percepcji](../ai_observatory/perception.py) pełne powtórzenia mogą zostać zastąpione zwartą reprezentacją w kontekście modelu. Kod przegląda jednak wszystkie przekazane zdarzenia, porównuje rzeczywistą ramkę z prognozą i buduje historię przejść od początku wywołania. Nie jest to jeszcze trwała pamięć między analizami ani dowód pominięcia odczytu źródła. Rekonstrukcja wewnętrzna, rekonstruowalność jawnej projekcji i równoważność odpowiedzi LLM są odrębnymi własnościami, co opisuje [kontrakt percepcji](PERCEPTION.md).

W nowym badaniu osobno raportujemy pominięcie pełnego powtórzenia w promptcie, uniknięcie ponownego obliczenia oraz uniknięcie odczytu. Zmniejszenie pierwszej wielkości nie dowodzi zmniejszenia pozostałych. Reszty przechowywane poza promptem nadal zajmują pamięć i muszą być dostępne w zadeklarowanym modelu rekonstrukcji.

## Checkpointy i porównanie stopnia dojrzałości

Zapisujemy checkpointy po 0, 8, 32 i 128 zakończonych obserwowanych operacjach rozwojowych. Operacja jest jednostką ekspozycji pamięci, nie niezależną próbą statystyczną. Sekwencję rozwoju, granice epizodów, politykę aktualizacji oraz sposób liczenia operacji zamrażamy przed oceną. Późniejsze checkpointy nie otrzymują łatwiejszego zestawu zadań.

Każdy checkpoint kopiujemy przed próbą na wspólnej, nieujawnionej rodzinie epizodów weryfikacyjnych. Kopie mają te same warunki początkowe aplikacji, zewnętrzne zdarzenia, budżety i losowość niezależną od decyzji. Dojrzała pamięć może zawierać wyłącznie dozwoloną historię rozwoju. Stan powstały podczas epizodu oceny nie przechodzi do następnego niezależnego epizodu. Dopuszczone aktualizacje wewnątrz epizodu muszą być identycznie opisane dla porównywanych ramion.

Główne porównanie, przykładowo checkpointu 128 z 0, wybieramy wcześniej. Pozostałe punkty opisują przebieg uczenia. Twierdzenie o progresji wymaga wcześniej określonego testu trendu lub skorygowanych porównań, nie wyboru najładniejszej krzywej. Osobno badamy nowość, dryf i powrót wcześniejszego reżimu. Poprawa średnia nie gwarantuje poprawy w każdym kroku.

## Przyjęcie kandydata i ochrona danych weryfikacyjnych

Zmianę rozwijamy na danych rozwojowych. Przed weryfikacją zamrażamy źródła, checkpoint, parametry, budżety, metrykę główną i progi. Porównujemy kandydata z dotychczasową zatwierdzoną wersją, nie z dowolnie osłabionym punktem odniesienia. Błąd schematu, utrata wymaganej tożsamości lub brak wymaganej rekonstrukcji blokują przyjęcie niezależnie od oszczędności.

Pierwsza droga akceptacji wymaga niegorszej jakości w zadanym marginesie oraz dodatniej, niepewnością potwierdzonej oszczędności kosztu. Dla straty \(L\) górna granica różnicy \(L_{kandydat}-L_{wersja\ obecna}\) musi mieścić się w zamrożonym marginesie. Dolna granica oszczędności kosztu musi przekraczać ustalone minimum. Brak istotnej różnicy jakości nie jest sam w sobie dowodem niegorszości.

Każdy kandydat musi dodatkowo zachować globalną bramkę jakości względem tej samej wersji odniesienia z początku cyklu oraz bezwzględne progi ochrony i użyteczności. Marginesu niegorszości nie można odnawiać przy każdym awansie: pięć dopuszczeń po 2 punkty procentowe pogorszenia nie uzasadnia łącznej utraty 10 punktów. Zamroź wspólny dopuszczalny margines całego cyklu, np. 2 pp, i uwzględnij oba porównania w budżecie błędu. Rosnącą przewagę wobec silniejszego punktu odniesienia oceniaj również bezpośrednio względem tego samego, zamrożonego konkurenta.

Druga droga wymaga dodatniej dolnej granicy poprawy skuteczności operacyjnej, przy zachowanej użyteczności i limitach kosztu. Obie drogi wymagają osobnej kontroli fałszywych blokad i czasu poprawnych operacji. Sposób wyboru między nimi ustalamy przed wynikami, z korektą wielokrotnego testowania. Wynik niedostatecznie precyzyjny oznacza brak rozstrzygnięcia, nie przyjęcie kandydata.

Rejestrujemy najwyżej pięć etapów kwalifikacji. Każdy otrzymuje świeży zestaw weryfikacyjny; użytego zestawu nie wolno ponownie traktować jako nieujawnionego po dostrojeniu metody. Przykładowy łączny budżet błędu wynosi 0,05, podzielonego po 0,01 na etap. Podział wewnątrz etapu między porównania i twierdzenia również wymaga zamrożenia. Pięć niezależnie wybieranych przedziałów 95% nie realizuje tego kontraktu.

Nie podglądamy częściowych wyników w celu wcześniejszego zatrzymania, zmiany liczebności lub wymiany kandydata. Dopuszczalny wyjątek wymaga wcześniej zarejestrowanej procedury sekwencyjnej i kontroli jej błędu. Po wyczerpaniu pięciu etapów nowy cykl wymaga nowego protokołu, a nie ponownego użycia już odsłoniętych prób.

## Koszty, punkty odniesienia i słabszy analizator

Rejestr kosztów obejmuje pozyskanie i transport danych, weryfikację pochodzenia, mapowanie, aktualizację i odtworzenie pamięci, pełne odczyty awaryjne, tokeny wejścia i wyjścia, wywołania modelu, CPU, GPU, szczyt pamięci, zapis artefaktów oraz czas do zastosowania reakcji. Liczymy także błędy i odmowy. Oddzielamy koszt rozwoju, start zimny, pracę po rozgrzaniu oraz amortyzację na wcześniej ustalonym horyzoncie.

Podstawowe odniesienia to pełna dostępna obserwacja, niezależnie zrealizowany pełny tracing, dokładna deduplikacja oraz kodowanie powtórzeń seryjnych. Używają tych samych wymaganych zabezpieczeń i granic danych. Obecny [symulator](../labs/adaptive_observability/engine.py) udostępnia O2 jako odpowiednik pól O1; nie zastępuje to przyszłej niezależnej instrumentacji. Osobne ablacje wyłączają pamięć, aktualizacje przyrostowe, aktywne odczyty, cyklometr i udział LLM w decyzji.

„Słabszy” wymaga dwóch opisów: mniejszego rzeczywistego budżetu obliczeniowego oraz wyniku niezależnej kalibracji zdolności istotnej dla zadania przy jednakowych obserwacjach. Liczba parametrów nie zastępuje obu pomiarów. Kalibracja ma własne dane i nie ujawnia późniejszych epizodów. Pary modeli, sprzęt i ograniczenia pozostają stałe podczas porównania metastruktur.

## Rozstrzygnięcie i zakres publikowanego wniosku

Wykonawca najpierw zamraża protokół, następnie buduje mechanizmy i kontrole, tworzy checkpointy na danych rozwojowych, a dopiero później uruchamia zaplanowane etapy weryfikacji. Niezależny weryfikator otrzymuje zamknięte odpowiedzi, dziennik rzeczywistych skutków i komplet kosztów. Raport zawiera także odrzuconych kandydatów, braki pokrycia, wycofania i przypadki utraty przewagi.

Można wykazać zachowanie określonych decyzji przy jawnych założeniach oraz obniżenie konkretnego kosztu. Przewaga rzeczywistego LLM i czasu reakcji wymaga osobnego pomiaru operacyjnego. Dopiero zgodność tych wyników pozwala stwierdzić, że w badanych warunkach rozwój metastruktury poprawił działanie całego układu mimo ograniczeń analizatora. Żaden z tych wyników samodzielnie nie dowodzi nieograniczonej, monotonicznej ani uniwersalnej przewagi.
