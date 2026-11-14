# HANDOFF – Übergabe an Claude 1 (Prüfung und Integration)

Stand: 2026-11-14 · Version 0.1.0 · erstellt von Claude 2

## 1. Projektziel

Lokale, deterministische Trading-Mini-KI, die Optionsflow-/Market-Maker-Mechanik aus einem Interview auf fünf Krypto-Perpetuals (BTC, ETH, SOL, XRP, ZEC; OKX, USDT-margined) überträgt und ausschließlich **simuliert** handelt. Ziel dieser Phase war technische Funktionsfähigkeit, kein Profitabilitätsnachweis.

## 2. Repository

| | |
|---|---|
| Repository-URL | **noch nicht vorhanden** – in der Entwicklungssitzung war kein GitHub-Konto verknüpft. Das Repository `crypto-market-maker-ai` liegt als lokales Git-Repository (ZIP mit `.git`) vor. Anlegen: privates Repo erstellen, `git remote add origin <URL>`, `git push -u origin main` |
| Branch | `main` |
| Commit | maßgeblich ist `git log -1`; Code-Stand dieser Übergabe: `00b50a4` |
| Sprache | Python ≥ 3.10, Abhängigkeit PyYAML, Tests mit pytest |

## 3. Was bitte zuerst geprüft werden sollte

1. **Live-Bestätigung der Datenadapter.** Aus der Entwicklungsumgebung waren `okx.com` und `deribit.com` gesperrt. Endpunkte, Feldnamen und Instrument-IDs sind nur gegen nachgebildete Antworten getestet. `check-instruments` und `live-check` am Zielsystem ausführen und die Ausgabe gegen `docs/data_sources.md` halten.
2. **Vorzeichen- und Einheitenkonvention des GEX** (`docs/mathematical_models.md` §2–3), insbesondere ob Deribit-`open_interest` bei linearen SOL/XRP-Optionen in Coins gemeldet wird.
3. **Regimefilter-Entscheidung für Strategie A** (`docs/strategy_rules.md`).
4. **Ausführungsmodell** der Paper-Engine auf zu optimistische Annahmen (`docs/paper_trading.md`).

## 4. Implementierte Module

| Modul | Pfad unter `src/crypto_market_maker_ai/` | Tests |
|---|---|---|
| Options-Engine | `options/black.py`, `options/gex.py` | `test_black.py` (10), `test_gex.py` (8) |
| Datenadapter, Validierung, Speicher | `data/` | `test_data.py` (13) |
| Marktstruktur | `market_structure/structure.py` | über Strategie- und App-Tests |
| Strategien | `strategies/` | `test_strategies.py` (15, inkl. Signalbewertung) |
| Signalbewertung | `signals/evaluator.py` | `test_strategies.py` |
| Risiko und Gebühren | `risk/` | `test_fees_risk.py` (16) |
| Paper-Trading | `paper_trading/engine.py` | `test_paper_engine.py` (15) |
| Reporting, ML-Schnittstelle | `reporting/stats.py`, `models/interface.py` | `test_reporting.py` (3) |
| Orchestrierung, CLI | `app.py`, `__main__.py`, `config.py` | `test_app.py` (6, End-to-End synthetisch) |

Architektur und Zyklusablauf: `docs/architecture.md`.

## 5. Strategieregeln (Kurzfassung, Details in `docs/strategy_rules.md`)

**A – Gamma-Wall-Reversal** (aus dem Interview): Long an der Put Wall, Short an der Call Wall. Warten, bis der Kurs das Level erreicht; flache Annäherung → Abweisungskerze; steile Annäherung → erst nach Rückeroberung (2 Schlusskurse). Stop hinter dem Strukturextrem, Ziel = nächstes signifikantes Gamma-Level, 50 % bei TP1 und Stop auf Einstand. Ausstieg, wenn die Wall wegrückt.

**B – Gamma-Driven-Breakout** (**nicht** aus dem Interview; Hypothese): bei negativem Szenario-Gamma Handel in Richtung eines bestätigten Durchbruchs durch Flip, Wall oder signifikanten Strike; Bestätigung über Steigung, Volumen-z und Volatilitätsexpansion. Stop zurück im Level, Ziel nächstes Level oder 3R. Ausstieg bei Fehlausbruch.

Gemeinsam: `NO_TRADE` bei fehlenden, fehlerhaften oder veralteten Optionsdaten, außerhalb der Fenster (nur A), am großen Verfallstag, bei Netto-Chance-Risiko < 1,2, Score < 50 oder verletzter Risikogrenze.

## 6. Mathematische Modelle

Black-76 auf den Forward (r = 0), ACT/365. `GEX = s · Γ · OI[Coins] · S² · 0,01` = USD-Delta je 1 % Bewegung. Walls = Strike mit größtem Call- bzw. Put-GEX. Flip = Nullstelle des Netto-GEX auf einem Kursraster. Dealer-Vorzeichen `s` ist eine **Annahme** (`classic` Standard, `dealer_short_all`, `dealer_long_all`); jede Ausgabe trägt den Szenarionamen. Sensitivität über IV ±20 %, Spot ±1 % und alle Szenarien.

## 7. Datenquellen

OKX v5 öffentlich: Instrumente, Kerzen, Trades, Orderbuch, Open Interest, Funding, Optionskennzahlen, Liquidationen. Deribit v2 öffentlich: Optionsketten für BTC, ETH, SOL, XRP. Keine kostenpflichtigen Dienste. Reihenfolge der Optionsquellen je Coin in `config/instruments.yaml`.

| Coin | Optionsdaten | Strategien |
|---|---|---|
| BTC, ETH | Deribit, ersatzweise OKX | aktiv |
| SOL, XRP | Deribit linear (geringe Liquidität) | aktiv, geringe Aussagekraft |
| ZEC | keine | datenbedingt inaktiv |

## 8. Gebührenmodell

Perp: Maker 0,02 %, Taker 0,05 %. Spot: Maker 0,08 %, Taker 0,10 %. Je Ausführung auf dem simulierten Ausführungswert, vier Maker/Taker-Kombinationen, Limit ≠ automatisch Maker. Optionale Übernahme der Kontogebühren über `/account/trade-fee` (ungetestet gegen die echte API).

## 9. Risikoparameter

10.000 USDT virtuell · Hebel 1× · 0,5 % Risiko je Trade inklusive Kosten · 2 % Tagesverlust (realisiert + offenes Risiko) · höchstens 5 Positionen · 40 % Positionswert je Position, 100 % gesamt · nur Modus `paper`.

## 10. Testergebnisse

| Prüfung | Ergebnis |
|---|---|
| `./scripts/run_tests.sh` | **86 bestanden**, 0 fehlgeschlagen, ~2 s (ausgeführt am 2026-11-14, Python 3.13) |
| Synthetischer End-to-End-Lauf (`demo`, `test_app.py`) | ausgeführt; Signal → Größe → Order → Fill → Ziel/Invalidierung → Trade → Bericht konsistent, Ledger = Summe der Netto-Ergebnisse |
| Live-Funktionsprüfung (≤ 15 min) | **nicht durchgeführt.** Ein Versuch endete nach 9 s kontrolliert mit `data_connection: FAILED` (Proxy 403). Es gibt keine Ergebnisse mit echten Marktdaten |
| Backtests | keine (auftragsgemäß) |

Synthetische Testdaten sagen nichts über reale Märkte aus.

## 11. Bekannte Einschränkungen

1. Adapter nicht live verifiziert; `ZEC-USDT-SWAP` und OKX-Optionsfamilien unbestätigt; regionale OKX-Einschränkungen ungeprüft.
2. Dealer-Positionierung ist nicht beobachtbar; Netto-GEX, Regime und Flip sind Szenariowerte.
3. Kosten übersteigen bei engen Stops den Stop-Abstand (`docs/crypto_adaptation.md`); das „1:10"-Profil des Interviews ist nicht übertragbar. Strategie B wird in ruhigen Phasen selten handeln.
4. Bar-basierte Simulation, feste Slippage, kein Orderbuchmodell.
5. Skew-, Surface- und „Convexity"-Signale des Interviews sind nicht umgesetzt (keine reproduzierbare Regel).
6. Handelsfenster und alle Schwellenwerte sind unvalidierte Setzungen.
7. Nach Ausfällen über 300 Minuten werden Stops in der Lücke nicht simuliert (Warnung im Protokoll).
8. Rohe Optionsketten werden nicht archiviert, nur Level-Schnappschüsse.
9. Kein WebSocket.

## 12. Offene Aufgaben

- [ ] Privates GitHub-Repository anlegen und pushen (Berechtigung fehlte)
- [ ] `check-instruments` und `live-check` am Zielsystem; Abweichungen in den Adaptern korrigieren
- [ ] Gebührenabfrage mit Nur-Lese-Schlüssel testen
- [ ] Unabhängige Prüfung durch Claude 1 (Punkte in Abschnitt 3)
- [ ] Danach: Paper-Trading starten, Daten sammeln, Auswertung nach `docs/future_validation.md`
- [ ] Optional: Archiv roher Optionsketten, Liquidationsdaten als Merkmal, WebSocket

## 13. Startbefehle

```bash
pip install -e ".[dev]"
./scripts/run_tests.sh
python -m crypto_market_maker_ai demo
python -m crypto_market_maker_ai check-instruments
python -m crypto_market_maker_ai live-check --minutes 10
python -m crypto_market_maker_ai run            # oder ./scripts/start_paper_trading.sh
python -m crypto_market_maker_ai report
```

## 14. Integrationshinweise

- Das bestehende Trading-Projekt wurde weder gelesen noch verändert.
- Einstiegspunkte für eine Integration: `options.gex.compute_profile()` und `scale_levels()` (Levels als Dict), `strategies.*.evaluate(Context)` (reine Funktionen), `paper_trading.engine.PaperEngine` (eigenständig mit `Store`).
- Der Order-Pfad ist absichtlich nicht vorhanden. Eine Live-Anbindung wäre eine Änderung des Sicherheitsrahmens und braucht eine ausdrückliche Entscheidung des Projektinhabers.
- Parameteränderungen in `config/strategies.yaml` ändern die Modellversion in den Trade-Datensätzen.
- Datenbanken, Protokolle und Berichte sind nicht versioniert (`.gitignore`).
