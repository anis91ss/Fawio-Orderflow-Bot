# Paper-Trading

Code: `paper_trading/engine.py`, `app.py`. Tests: `tests/test_paper_engine.py`, `tests/test_app.py`. Es existiert kein Codepfad zu einer echten Order.

## Start

```bash
pip install -e ".[dev]"
python -m crypto_market_maker_ai check-instruments        # Instrumente und Optionsquellen live prüfen
python -m crypto_market_maker_ai live-check --minutes 10  # Funktionsprüfung, hart auf 15 min begrenzt
python -m crypto_market_maker_ai run                      # unbeaufsichtigter Betrieb bis Strg+C
python -m crypto_market_maker_ai run --hours 24
python -m crypto_market_maker_ai report                   # Statistik nach reports/
python -m crypto_market_maker_ai demo                     # Selbsttest mit SYNTHETISCHEN Daten
```

Daten: `data/paper.sqlite`, Protokoll: `logs/paper.log`. Die Funktionsprüfung nutzt eine eigene Datenbank (`data/live_check.sqlite`).

## Ausführungsmodell

| Vorgang | Simulation | Klassifikation |
|---|---|---|
| Market-Einstieg | Eröffnung des Folgebars, verschlechtert um Slippage + Spread/2 | Taker |
| Ruhendes Limit (`limit_post_only`) | zum Limitpreis, nur wenn ein späterer Bar **durch** den Preis handelt; verfällt nach 5 Bars | Maker |
| Kreuzendes Limit | mit `post_only` abgelehnt, sonst wie Market | Taker |
| Stop-Loss | Stop-Preis, bei Kurslücke Bar-Eröffnung; verschlechtert um Kosten | Taker |
| Take-Profit | Zielpreis, nur bei Durchhandeln | Maker |
| Stop und Ziel im selben Bar | Stop gewinnt | – |
| Maker-Einstieg und Ziel im selben Bar | Ziel wird nicht ausgeführt (Reihenfolge unbekannt) | – |
| Zeitstopp, Invalidierung | Schlusskurs, verschlechtert um Kosten | Taker |
| Teilausführung | je Bar höchstens 10 % des Bar-Volumens; Rest bleibt offen | – |
| Funding | je Fälligkeit: −Seite × Menge × Preis × Satz (Long zahlt bei positivem Satz); idempotent | – |

Orderzustände: `NEW`, `PARTIALLY_FILLED`, `FILLED`, `CANCELED`, `EXPIRED`, `REJECTED`.

## Buchhaltung

Jede Geldbewegung steht im Ledger (`pnl`, `fee`, `funding`). Kapital = Startkapital + Summe Ledger. Je Trade gilt:

```
Netto = Brutto − Slippage − Gebühren + Funding
```

`Brutto` ist das Kursergebnis zu Referenzpreisen vor allen Kosten.

## Gespeicherte Felder je Trade (`trades`)

Coin, Instrument, Strategie, Signal- und Einstiegszeit, Ausstiegszeit, Einstiegs- und Ausstiegspreis, Menge, Seite, Stop, TP1/TP2, Maker-/Taker-Klassifikation für Einstieg und jeden Ausstieg, Ausstiegsgründe, Gebühren, Funding, Slippage, Brutto, Netto, Regime-Label, Signalbegründung, Score, verwendete Marktdaten (Levels, Sensitivität, Struktur, Orderflow, letzter Bar), alle Fills, Gebührenmodell samt Quelle, Software- und Modellversion (`rules-v1+<Hash der Strategiekonfiguration>`), Datenherkunft, geplantes Risiko.

## Neustart

Offene Orders, Positionen, Ledger, zuletzt verarbeiteter Bar und Startkapital liegen in SQLite. Nach dem Start werden alle seitdem bestätigten Bars nachverarbeitet (bis zu 300 Minuten Historie). Bei längerer Unterbrechung wird die Lücke im Protokoll gewarnt; Stops in der Lücke werden nicht simuliert.

## Bekannte Vereinfachungen

- Bar-basiert: die Reihenfolge innerhalb eines Bars ist unbekannt, daher die konservativen Regeln oben.
- Slippage ist ein fester Satz, kein Orderbuchmodell.
- Kein Liquidationsmodell (bei 1× Hebel nicht relevant).
- Funding-Preis ist der Eröffnungskurs des Bars zur Fälligkeit, nicht der Mark-Preis.
