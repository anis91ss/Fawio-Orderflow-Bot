# Changelog

## 0.1.0 – 2026-11-14

Erste Entwicklungsphase (Claude 2).

- Interview vollständig analysiert; Aussagen nach belegt / etabliert / Hypothese / Erweiterung getrennt.
- Options-Engine: Black-76, Delta, Gamma, Vega, implizite Volatilität, prämienbereinigtes Delta, GEX, Call/Put Walls, Gamma Flip, Verfallsgewichtung, Sensitivitätsanalyse, drei Dealer-Szenarien.
- Datenadapter OKX v5 und Deribit v2 (nur lesend, Pfad-Allowlist, Rate-Limit, Wiederholung), Validierung, SQLite.
- Strategien Gamma-Wall-Reversal und Gamma-Driven-Breakout mit Entry, Stop, Take-Profit, Invalidierung, No-Trade.
- Signalbewertung, Positionsgröße inklusive Kosten, Tagesverlust- und Expositionslimits.
- Paper-Trading-Engine: Maker/Taker, Slippage, Spread, Teilausführungen, Funding, Ledger, Wiederherstellung nach Neustart.
- Reporting für zehn Coin-Strategie-Kombinationen; ML-Schnittstelle ohne Training.
- 86 Tests.

Offen: Live-Funktionsprüfung und Live-Bestätigung der Adapter (kein Zugriff auf OKX/Deribit aus der Entwicklungsumgebung); GitHub-Repository (kein GitHub-Zugriff).

Entscheidung während der Entwicklung: Regimefilter von Strategie A von `NON_NEGATIVE` auf `ANY` gestellt (Begründung in `docs/strategy_rules.md`).
