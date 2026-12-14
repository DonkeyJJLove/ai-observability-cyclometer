# Zachowane próby rozwojowe

`pilot-3`: pierwszy sweep trzech seedów, master seed 12345. Pole `context_byte_reduction` jest w tym zapisie null, ponieważ prototyp odczytywał błędną nazwę pola. Poprawiono raportowanie, zachowując ten oryginał. Ten pilot nie zawiera pełnego strumienia runtime i nie jest kwalifikacją.

`verifier-pilot-2`: dwa seedy, master seed 12346, użyte do przygotowania niezależnego weryfikatora. Zawiera pełny strumień i manifest źródeł z tego etapu.

Żadna z tych prób nie jest ukrytym zbiorem końcowym. Seedy 0–11 i 2**63+117 z testów oraz jawne scenariusze macierzy percepcji również są danymi rozwojowymi. Cała opublikowana kampania ma charakter inżynierski.
