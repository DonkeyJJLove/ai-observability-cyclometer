# Weryfikacja poprawki utrzymaniowej 0.1.2

[PR #1](https://github.com/DonkeyJJLove/ai-observability-cyclometer/pull/1) scalono do `main` w commicie `de413e16ba6124ec61ba25154894e4d49d1bf970`. Sprawdzona wersja 0.1.2 pochodzi z [commitu 7da26e6](https://github.com/DonkeyJJLove/ai-observability-cyclometer/commit/7da26e6748d3ec26373978833d8dd06a0556874f), drzewo Git `14085b0453ba5336ee20c73e6d8f5ba3db0f8bbc`.

## Wynik

[Końcowe CI](https://github.com/DonkeyJJLove/ai-observability-cyclometer/actions/runs/49170565173) zaliczyło wszystkie cztery warianty: Ubuntu i Windows, Python 3.11 i 3.13. Ubuntu: po 108 zaliczonych testów. Windows: po 107 zaliczonych i jednym zamierzonym pominięciu testu uprawnień POSIX, łącznie po 108 testów. Każdy wariant zbudował i zainstalował pakiet oraz potwierdził wersję CLI 0.1.2. Szczegóły są w [ci-verification.json](ci-verification.json).

Na MOON zbudowano pakiet wheel i zainstalowano go w oddzielnym środowisku `venv-maintenance-0.1.2`. Pełny zestaw uruchomiono z izolacją interpretera `-I`: testy zaimportowały zainstalowany pakiet. Wynik: **107 zaliczonych, 0 błędów, 0 niepowodzeń i 1 przewidziane pominięcie**, razem 108 testów. Wszystkie 23 pliki kodu i zasobów pakietu odpowiadały natywnemu checkoutowi wskazanego commitu. Skróty w pokwitowaniu dotyczą bajtów checkoutu i instalacji na Windows; tożsamość wersji repozytorium wskazują commit i drzewo Git.

Pakiet, CLI, odpowiedź zdrowia API, metadane stanu i panel mają wersję 0.1.2. Zachowano wcześniejsze środowisko `venv-v2` z wersją 0.1.1 oraz zamrożone źródła `source-v2r4`. Zakres wdrożenia obejmuje instalację i jej sprawdzenie; podczas tej operacji nie uruchamiano stałej usługi monitorowania. CLI jest dostępne pod:

```powershell
& 'C:\ProgramData\SentinelX\workspace\aioc-release-20261213\venv-maintenance-0.1.2\Scripts\ai-observatory.exe' --version
```

## Ślad weryfikacji

[native-verification.json](native-verification.json) zawiera wersję interpretera, skróty zainstalowanych plików, wynik testów i skrót zbudowanego pakietu. [native-unit-tests.txt](native-unit-tests.txt) jest pełnym logiem zestawu. [verify_installed.py](verify_installed.py) pokazuje sposób sprawdzania izolowanej instalacji i powiązania jej ze wskazanym commitem. Skrypt przyjmuje ścieżkę checkoutu oraz katalog pokwitowania zawierający zbudowany wheel w podkatalogu `dist`.

Kontrole utrzymaniowe nie wykonują nowego badania modeli. **17/17 bramek i 21,23% redukcji tokenów wejściowych pozostają historycznymi wynikami 0.1.1 przy commicie b16acd67ff8fd13b455e5afb45b28d9acf9f9946.** Dla poprawki 0.1.2 liczba nowych rzeczywistych wywołań modeli wynosi 0, a nowa kwalifikacja modelowa ma status `NOT_RUN`.
