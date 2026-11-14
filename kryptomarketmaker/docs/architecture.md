# Architektur

Lokale Python-Anwendung (≥ 3.10), einzige Laufzeitabhängigkeit PyYAML. Kein Sprachmodell, kein Netzwerkzugriff außer öffentlichen Marktdaten.

```
OKX REST ─┐                                   ┌─ Strategy A  Gamma-Wall-Reversal
Deribit ──┼─ Data Engine ─ Validation ─┬─ Options Analytics ─┤
          │   (http, okx, deribit)     │   (black, gex)      └─ Strategy B  Gamma-Driven-Breakout
          │                            └─ Market Structure            │
          │                                (ATR, RV, Slope, Regime)   ▼
          │                                              Signal Evaluation (Score, Netto-CRV)
          │                                                           ▼
          └────────────── SQLite (storage) ◄── Paper-Trading ◄── Risk Engine (Größe, Limits)
                                │                Engine
                                └──► Reporting (Statistik je Coin × Strategie)
```

| Modul | Pfad | Aufgabe |
|---|---|---|
| Data Engine | `data/http.py`, `okx.py`, `deribit.py`, `validation.py`, `storage.py`, `models.py` | Abruf (nur GET, Pfad-Allowlist), Rate-Limit, Wiederholung, Normalisierung, Prüfung, SQLite |
| Options Analytics | `options/black.py`, `gex.py` | Black-76, Greeks, GEX, Walls, Flip, Sensitivität |
| Market Structure | `market_structure/structure.py` | ATR, realisierte Vola, Steigung, Volumen-z, Regime-Label, Sessions, Verfallstag |
| Strategy Engine | `strategies/gamma_wall_reversal.py`, `gamma_breakout.py`, `base.py` | Signale und Invalidierung |
| Signal Evaluation | `signals/evaluator.py` | Score, Netto-Chance-Risiko |
| Risk Engine | `risk/fees.py`, `sizing.py` | Gebühren, Positionsgröße, Tages- und Expositionslimits |
| Paper-Trading | `paper_trading/engine.py` | Orders, Fills, Positionen, Funding, Ledger, Wiederherstellung |
| Reporting | `reporting/stats.py` | Kennzahlen, JSON/Markdown |
| ML-Schnittstelle | `models/interface.py` | Protokoll, Feature-Zeile, zeitlich korrekter Split; kein Training |
| Orchestrierung | `app.py`, `__main__.py`, `config.py` | Zyklus, CLI, Konfiguration |
| Synthetik | `data/synthetic.py` | Testdaten, klar gekennzeichnet |

## Ablauf eines Zyklus (`App.cycle`, je Coin)

1. Instrument vorhanden? Sonst überspringen.
2. 1-Minuten-Kerzen laden, nur bestätigte verwenden, validieren. Bei Problemen: keine Aktion.
3. Neue Bars chronologisch verarbeiten: fälliges Funding buchen, dann Fills, Stops und Ziele simulieren.
4. Optionsdaten alle 5 min aktualisieren, Levels berechnen und auf den Perp umrechnen, Schnappschuss speichern.
5. Je Strategie: offene Position → Invalidierung prüfen. Sonst Signal → Bewertung → Größe → Limits → simulierte Order.
6. Signale speichern (`NO_TRADE` nur bei geänderter Begründung).

Signale entstehen einmal je bestätigtem Bar und werden frühestens am Folgebar ausgeführt (kein Look-ahead).

## Sicherheitskonstruktion

- `JsonHttpClient` kennt nur GET und lehnt jeden Pfad außerhalb der Allowlist ab (`/api/v5/public/`, `/market/`, `/rubik/`, `/account/trade-fee`). `/api/v5/trade/*` ist nicht erreichbar; es gibt keinen Order-Code. Test: `test_order_endpoints_are_unreachable`.
- `risk.mode` akzeptiert nur `paper`.
- API-Schlüssel werden ausschließlich aus Umgebungsvariablen gelesen (optional, nur für die Gebührenabfrage) und nie gespeichert.
- Eine Datenbank enthält entweder echte oder synthetische Daten; Mischen wird verweigert.

## Entscheidungen (eigenständig getroffen)

| Entscheidung | Begründung |
|---|---|
| REST-Polling statt WebSocket | Signale auf 1-Minuten-Bars; einfacher, robuster, keine Zusatzabhängigkeit |
| Deribit vor OKX als Optionsquelle | Deribit hält den Großteil der Krypto-Optionsliquidität; kostenlos und ohne Konto |
| SQLite, keine Rohdaten in Git | Neustartfest, ohne Serverdienst |
| Nur Standardbibliothek + PyYAML | Dauerbetrieb ohne Abhängigkeitspflege |
| Schließende Fills konservativ | Stop vor Take-Profit im selben Bar; Limit braucht Durchhandeln |
| Regimefilter A = `ANY` | siehe `strategy_rules.md` |
| Positionsobergrenze 40 % des Kapitals | mehrere Coins parallel bei 1× Hebel |
