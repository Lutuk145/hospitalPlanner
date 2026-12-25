# Plánovač služeb lékařů

Konzolová aplikace pro sestavování rozpisů denních a nočních služeb v nemocnici.
Nemocnice, lékaři i pravidla se popisují v konfiguraci, zdrojový kód se kvůli nim nemění.

| | |
|---|---|
| Autor | Lutuk145 (jméno a třída: DOPLNIT) |
| Kontakt | lukas.knej@gmail.com |
| Škola | SPŠE Ječná |
| Verze | 0.1.0 |
| Charakter | Školní projekt |

## Stav

Verze 0.1.0 načte zadání z JSON, zkontroluje ho a česky vypíše, jak mu rozumí. Rozpisy zatím nehledá.

## Spuštění

Je potřeba Windows a Python 3.10 nebo novější. Žádné další knihovny se neinstalují.

```
bin\start.bat
bin\start.bat config\VT2.json
```

Bez parametru se načte `config\VO1.json`. Testy se spouštějí z kořene projektu:

```
py -m unittest discover -s test
```

## Struktura

| Cesta | Obsah |
|---|---|
| `src/config.py` | datový model, načtení a kontrola JSON |
| `src/describe.py` | český popis zadání |
| `src/main.py` | vstupní bod |
| `config/` | ukázkové situace |
| `test/` | testy |
| `bin/` | spouštěcí skript |

## Konfigurace

Soubor JSON v kódování UTF-8. Neznámá nebo chybějící položka je chyba, aby překlep tiše nezměnil význam pravidla.

| Položka | Povinná | Význam |
|---|---|---|
| `name` | ano | název situace |
| `start` | ano | první den, `RRRR-MM-DD` |
| `days` | ano | počet dnů, 1 až 366 |
| `shifts` | ano | služby: `name`, `start` (`HH:MM`), `hours` (výchozí 12) |
| `doctors` | ano | lékaři: `name`, `qualifications` (seznam, nepovinné) |
| `demand` | ano | obsazení služeb |
| `rules` | ne | pravidla |
| `run` | ne | nastavení výpočtu |

### Výběr dnů (`days`)

Podmínky platí zároveň. Bez výběru platí položka každý den.

| Položka | Příklad | Význam |
|---|---|---|
| `weekdays` | `["mon", "fri"]` | dny v týdnu: `mon tue wed thu fri sat sun` |
| `weeks` | `[2]` | kalendářní týdny (po až ne), první týden období má číslo 1 |
| `dates` | `["2027-01-08"]` | konkrétní data |
| `from`, `to` | `"2027-01-08"` | rozsah včetně krajních dnů |
| `except` | `{"weeks": [4]}` | výběr dnů, které se odeberou |

### Obsazení (`demand`)

`doctors` je přesný počet lékařů na službě, `qualified` nejmenší počet lékařů s danou kvalifikací.
Nepovinné `shifts` a `days` určují, kde položka platí. Když na jednu službu sedí víc položek, platí poslední.

```json
{"shifts": ["denni"], "days": {"weekdays": ["sat", "sun"]}, "doctors": 2, "qualified": {"chirurgie": 1}}
```

### Pravidla (`rules`)

Kde `doctors` není povinné a chybí, platí pravidlo pro každého lékaře zvlášť.

| `type` | Povinné | Nepovinné | Význam |
|---|---|---|---|
| `count` | `min` nebo `max` | `doctors`, `shifts`, `days`, `period` | počet služeb lékaře za `day`, `week` nebo `whole` (výchozí) |
| `consecutive` | `max` | `doctors`, `shifts` | nejvyšší počet dnů za sebou |
| `succession` | `first`, `next` | `doctors` | po službě `first` nesmí další den přijít `next` |
| `not_together` | `doctors` | `shifts`, `days` | žádní dva z uvedených nejsou na stejné službě |
| `only_with` | `doctors`, `with` | `shifts`, `days` | lékař slouží jen s aspoň jedním z `with` |
| `preference` | `doctors` | `shifts`, `days` | nezávazné přání |

Převod častých vět:

| Věta | Pravidlo |
|---|---|
| Adam nemůže v pondělí | `{"type": "count", "doctors": ["Adam"], "days": {"weekdays": ["mon"]}, "max": 0}` |
| Cyril jen v noci | `{"type": "count", "doctors": ["Cyril"], "shifts": ["denni"], "max": 0}` |
| Nejvýše jedna služba denně | `{"type": "count", "period": "day", "max": 1}` |
| Ne dvě noční po sobě | `{"type": "consecutive", "shifts": ["nocni"], "max": 1}` |

### Výpočet (`run`)

| Položka | Výchozí | Význam |
|---|---|---|
| `mode` | `all` | `all` všechny rozpisy, `limit` prvních N, `timeout` po časový limit |
| `limit` | 1 | N pro režim `limit` |
| `timeout` | 60 | sekundy pro režim `timeout` |
| `processes` | počet logických procesorů | počet výpočetních procesů, 1 až 61 |
| `stored` | 1000 | kolik rozpisů se nejvýše uloží na disk |

## Verze

| Verze | Změny |
|---|---|
| 0.1.0 | datový model, kontrola zadání, ukázkové situace |
