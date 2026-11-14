# crypto-market-maker-ai

Deterministisches Paper-Trading-System, das Optionsflow- und Market-Maker-Mechanik (Gamma Exposure, Call/Put Walls, Gamma Flip) auf OKX-USDT-Perpetuals für BTC, ETH, SOL, XRP und ZEC überträgt.

**Es werden keine echten Orders gesendet.** Der HTTP-Client kann nur lesende Marktdaten-Endpunkte aufrufen. Das System behauptet keine Profitabilität; es ist die Infrastruktur, um die zugrunde liegenden Hypothesen mit echten Marktdaten und simulierten Trades zu prüfen.

## Stand (v0.1.0)

| Bereich | Status |
|---|---|
| Interview-Analyse, Strategiespezifikation | fertig (`docs/`) |
| Options-Engine (Black-76, GEX, Walls, Flip, Sensitivität) | implementiert, getestet |
| Strategien Gamma-Wall-Reversal und Gamma-Driven-Breakout | implementiert, getestet |
| Risiko, Gebühren, Paper-Trading, Speicherung, Reporting | implementiert, getestet |
| OKX-/Deribit-Adapter | implementiert, **nur gegen nachgebildete Antworten getestet** |
| Live-Funktionsprüfung | **offen** – in der Entwicklungsumgebung waren OKX und Deribit nicht erreichbar |
| GitHub-Repository | **offen** – kein GitHub-Zugriff in der Entwicklungssitzung; Repository lokal vorbereitet |
| ZEC | Kerzen werden gesammelt, Strategien datenbedingt inaktiv (kein Optionsmarkt) |

86 automatisierte Tests, Laufzeit unter 5 Sekunden, ohne Netzwerk.

## Schnellstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
./scripts/run_tests.sh
python -m crypto_market_maker_ai demo                      # Selbsttest, synthetische Daten
python -m crypto_market_maker_ai check-instruments         # Live: Instrumente und Optionsquellen prüfen
python -m crypto_market_maker_ai live-check --minutes 10   # Live-Funktionsprüfung, maximal 15 min
python -m crypto_market_maker_ai run                       # Paper-Trading starten
python -m crypto_market_maker_ai report                    # Auswertung
```

Optional für tatsächliche Kontogebühren (Nur-Lese-Schlüssel, wird nie gespeichert): `OKX_API_KEY`, `OKX_API_SECRET`, `OKX_API_PASSPHRASE` als Umgebungsvariablen.

## Konfiguration

`config/instruments.yaml` · `config/strategies.yaml` · `config/risk.yaml` · `config/fees.yaml` – alle Parameter zentral, keine Werte im Code außer dokumentierten Standardwerten.

## Dokumentation

| Datei | Inhalt |
|---|---|
| `HANDOFF.md` | Übergabe an den prüfenden Account |
| `docs/interview_analysis.md` | Aussagen des Interviews mit Zeitstempeln, getrennt nach belegt / etabliert / Hypothese / Erweiterung |
| `docs/market_mechanics.md` | gesicherte Mechanik und offene Hypothesen |
| `docs/crypto_adaptation.md` | Datenlage je Coin, Unterschiede zum Index-Setup, Kostenbefund |
| `docs/mathematical_models.md` | Formeln, Einheiten, Vorzeichenkonventionen |
| `docs/strategy_rules.md` | Entry, Exit, Stop, Invalidierung, No-Trade |
| `docs/risk_management.md` | Gebühren, Positionsgröße, Limits |
| `docs/paper_trading.md` | Ausführungsmodell, Buchhaltung, Neustart |
| `docs/data_sources.md` | Endpunkte, Robustheit, offene Prüfungen |
| `docs/architecture.md` | Module, Zyklus, Entscheidungen |
| `docs/future_validation.md` | spätere statistische Prüfung |

## Sicherheitsrahmen

Kein Echtgeldhandel · keine Order-Endpunkte · keine gespeicherten Schlüssel · keine erfundenen Ergebnisse · keine erzwungenen Signale · echte und synthetische Daten nie in derselben Datenbank.
