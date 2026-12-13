# Zachowana negatywna kwalifikacja 0.1.0 / v1

Ta próba zakończyła się **FAIL** i nie dopuściła wersji 0.1.0 do publikacji jako zakwalifikowanego produktu. Oryginalny `public-summary.json` pozostaje niezmieniony. Zaliczone zostało 11 z 17 bramek. `source-snapshot.zip` zawiera dokładne źródła tej próby wraz z manifestem transferu; wszystkie 40 skrótów z `source-freeze.json` zgadzają się z zachowanym archiwum.

Dowód strukturalny objął 96 stanów rozwojowych i 864 stany holdout z horyzontem trzech zdarzeń. Obie enumeracje przeszły. W trzech parach rzeczywiste wejścia Bielika wyniosły łącznie 17 076 tokenów dla pełnego kontekstu i 13 087 dla skróconego, czyli o 23,3603% mniej. Ta liczba nie stanowi zaliczonej przewagi produktu: warunek kosztowy wymaga również kompletnych zaakceptowanych porównań jakości.

W aktywnej analizie model pozyskał trzy nowe zdarzenia i zacytował je w ustaleniu, lecz jego jedyna oceniana decyzja śledzenia wskazała zdarzenie obecne już przed dodatkowym odczytem. Dlatego nie zaliczono wykorzystania nowej obserwacji w ocenianej decyzji. W obu ramionach przypadku automatyzacji model podał prawidłowe wartości śledzonego zdarzenia, ale w cytowaniach ustalenia umieścił numery sekwencji zapisane jako tekst zamiast identyfikatorów zdarzeń. Walidator odrzucił obie odpowiedzi. Pozostałe dwie pary przeszły. Bramki kontroli nie przeszły z powodu odrzuconych odpowiedzi; nie jest to dowód zaobserwowanego fałszywego przypisania AI przez zaakceptowaną decyzję.

`diagnosis-public.json` jest jawną publiczną projekcją historycznej diagnostyki: zawiera statusy, kody odrzuceń, liczniki i skróty pominiętych materiałów. Surowe odpowiedzi modelu oraz pełne treści ocen i krotek modelowych pominięto. Oryginalny `diagnosis.json` zachowano prywatnie, a jego skrót SHA-256 znajduje się w projekcji.

`EXPORT_MANIFEST.json` pozostaje bajtowo niezmienionym zapisem wcześniejszego eksportu, dlatego nadal wymienia oryginalny plik diagnostyczny. Publiczny zestaw stosuje jawny `PUBLICATION_FILTER.json`, który wiąże pominięty wpis i jego skrót z publicznym zamiennikiem, jego skrótem oraz przyczyną pominięcia treści. Filtr nie zmienia oceny próby. Podstawowy `public-summary.json`, zachowane pokwitowania, manifesty zamrożenia i archiwum źródeł pozostają bajtowo identyczne.

Końcowy manifest wydania obejmuje rzeczywiste pliki publicznego zestawu po zastosowaniu filtra. Obejmuje również `source-snapshot.zip`, dodane po pierwotnym eksporcie. Pełny prywatny stan i materiały modelowe pozostają u operatora.

Dalszy rozwój traktuje tę próbę i jej dane jako wykorzystane. Kolejnego uruchomienia nie wolno opisywać jako powtórzenia tej samej niezależnej próby. Nowa kwalifikacja wymaga jawnej wersji, zamrożenia i nieużytych danych; progi jakości i oszczędności pozostają bez zmian.
