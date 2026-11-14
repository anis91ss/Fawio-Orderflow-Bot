# Spätere Validierung

Diese Phase ist bewusst **nicht** Teil der aktuellen Entwicklung. Es liegen keine Backtest-Ergebnisse vor und es wurden keine Parameter optimiert.

## 1. Datensammlung

`python -m crypto_market_maker_ai run` sammelt Kerzen, Level-Schnappschüsse, alle Signale samt Ablehnungsgründen und alle Paper-Trades. `report` wertet je Coin × Strategie (zehn Kombinationen) aus: Anzahl, Trefferquote, Durchschnittsgewinn und -verlust, Profit Factor, Erwartungswert, Maximum Drawdown, Netto, Gebühren, Funding, Slippage, Ergebnis je Regime.

## 2. Mindestanforderungen vor jeder Aussage

- Unter 30 Trades je Kombination markiert der Bericht die Statistik als nicht interpretierbar. Für belastbare Aussagen sind eher 100+ nötig.
- Mehrere Marktphasen abdecken.
- Zuerst prüfen, ob die Simulation plausibel ist (Fills, Slippage), dann die Ergebnisse.

## 3. Prüfreihenfolge

1. **Nullhypothese:** Sind Trades an Walls besser als Trades an zufälligen Strikes mit gleicher Regel?
2. **Regime:** Unterscheidet sich das Ergebnis nach gespeichertem Regime-Label? Erst dann einen Regimefilter für Strategie A erwägen.
3. **Dealer-Szenario:** Erklären `classic` oder `dealer_short_all` die Ergebnisse besser?
4. **Score:** Korreliert der Signal-Score mit dem Ergebnis?
5. **Kosten:** Anteil der Gebühren am Bruttoergebnis; Vergleich Market- gegen Post-only-Einstieg.

## 4. Statistische Modelle

`models/interface.py` stellt bereit: `SignalModel`-Protokoll, `feature_row` (nur Merkmale, die zum Signalzeitpunkt bekannt waren) und `chronological_split` (Trainings-Trades müssen vor Beginn des Testzeitraums abzüglich Sperrfrist geschlossen sein). Ein Modell darf Signale nur verwerfen, nie erzeugen, und keine Risikogrenze lockern.

## 5. Parameteränderungen

Jede Änderung in `config/strategies.yaml` ändert den Hash in der Modellversion; Trades verschiedener Versionen sind getrennt auswertbar. Parameter nur auf dem Trainingsteil anpassen und auf dem Testteil bestätigen.
