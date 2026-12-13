# Granica bezpieczeństwa

Produkt służy obronnej obserwacji źródeł i procesów należących do operatora. Pozyskiwanie dodatkowego dowodu jest ograniczonym odczytem istniejącego stanu. Model nie otrzymuje powłoki, nie wybiera dowolnych adresów, nie uruchamia skanera i nie blokuje systemów.

## Co chroni ten projekt

Niezaufane treści logów pozostają danymi. Parser ogranicza rozmiar, głębokość i liczbę elementów. Wbudowana redakcja obejmuje typowe pola i wzorce sekretów, lecz nie gwarantuje wykrycia każdej danej osobowej lub każdego nietypowego klucza. Ogranicz dane już u źródła, zanim prześlesz je do magazynu lub modelu.

Znany producent jest związany z kluczem, rodzajem aktora i komponentem. Niezaufana etykieta, podobieństwo zachowania, marker lub opinia LLM nie dają statusu potwierdzonego AI. Odpowiedź modelu musi odwoływać się do pozyskanych identyfikatorów; nie może podnieść poziomu pochodzenia ponad deterministycznie sprawdzone dowody.

API wymaga tokenu, sprawdza Host/Origin i działa na loopback. Panel nie interpretuje logów jako HTML. Proxy usuwa dostarczone z zewnątrz nagłówki zaufania, nie przekazuje wewnętrznych tokenów w logach, nie podąża za przekierowaniami i nie ponawia żądań o niepewnym skutku. Błąd początkowego zapisu obserwacji zatrzymuje wysłanie danego żądania.

## Założenia

Operator kontroluje hosta, instrumentację, rejestrację producentów i dostęp do katalogu stanu. Endpoint lokalnego modelu jest zaufanym procesem do przetwarzania przekazanych mu danych. Wszystkie działania objęte konkretnym wnioskiem muszą być pokryte instrumentacją i pozyskanym oknem. Logowanie deklaracji nie zastępuje niezależnego pomiaru rzeczywistego skutku.

Przejęty host administracyjny, klucz producenta lub klucz łańcucha może wystawiać poświadczenia. Tego nie naprawia model ani kolejny skrót w tej samej domenie zaufania. Do większej granicy zaufania potrzebne są niezależni obserwatorzy, oddzielna kontrola kluczy i chronione checkpointy. Uwierzytelniona deklaracja komponentu nie jest sprzętowym attestation.

Zdarzenia poza instrumentacją, usunięte przed przyjęciem, nieznane formaty, brakujące źródła i ograniczone okna mogą pozostawić nierozstrzygnięte działania. Program nie deklaruje uniwersalnego wykrywania wrogiego AI z anonimowych logów. Równie kompletna i uwierzytelniona konwencjonalna telemetria może dać tę samą przewagę informacyjną.

## Utrzymanie i zgłoszenia

Zachowaj wersję pakietu, konfigurację bez sekretów, identyfikatory spraw i checkpointy dla odtwarzania wyników. Po zmianie kodu, modelu, źródła lub schematu ponownie zweryfikuj zakres deklarowanych właściwości. Publiczne zgłoszenia mogą zawierać minimalny zanonimizowany opis błędu i wersję; nie dołączaj kluczy, tokenów, bazy prywatnych logów ani pełnych pokwitowań z wrażliwą treścią. Brak skonfigurowanego prywatnego kanału w repozytorium nie oznacza zgody na ujawnienie sekretów.
