# Übertragung auf Krypto

Stand der Prüfung: 2026-11-14. **Aus der Entwicklungsumgebung waren `okx.com` und `deribit.com` nicht erreichbar** (Netzwerk-Allowlist). Alle Angaben zur Verfügbarkeit stammen aus öffentlicher Dokumentation und sind am Zielsystem mit `python -m crypto_market_maker_ai check-instruments` zu bestätigen. Bis dahin gelten sie als **nicht live verifiziert**.

## Verfügbarkeit je Coin

| Coin | OKX-Perp (zu prüfen) | Optionsmarkt | Optionsliquidität | Status der Strategien |
|---|---|---|---|---|
| BTC | `BTC-USDT-SWAP` | Deribit (invers + linear), OKX `BTC-USD` | hoch; tägliche Verfälle | aktiv |
| ETH | `ETH-USDT-SWAP` | Deribit (invers + linear), OKX `ETH-USD` | hoch; tägliche Verfälle | aktiv |
| SOL | `SOL-USDT-SWAP` | Deribit linear USDC (Multiplikator 10 SOL) | gering; bis zu 2 Tagesverfälle | aktiv, geringe Aussagekraft |
| XRP | `XRP-USDT-SWAP` | Deribit linear USDC (Multiplikator 1000 XRP) | gering | aktiv, geringe Aussagekraft |
| ZEC | `ZEC-USDT-SWAP` | kein gelisteter Optionsmarkt bekannt | – | **datenbedingt inaktiv** |

- Für ZEC liefern beide Strategien `NO_TRADE` mit `DATA_INACTIVE`. Kerzen werden trotzdem gesammelt. Es wird keine Positionierung geschätzt oder erfunden.
- Ob OKX weitere Options-Underlyings führt, fragt `check-instruments` über `/public/underlying` ab.
- Regionale Einschränkungen (EU/EEA-Einheit von OKX, Verfügbarkeit von Perpetuals für Privatkunden) konnten nicht geprüft werden. `okx_base_url` ist konfigurierbar.

## Datenlage je Kategorie

| Daten | Quelle | Art |
|---|---|---|
| Open Interest je Strike | OKX `open-interest` (`oiCcy`), Deribit `get_book_summary_by_currency` | beobachtet |
| Implizite Volatilität, Forward | OKX `opt-summary` (`markVol`, `fwdPx`), Deribit `mark_iv`, `underlying_price` | Börsen-Mark, beobachtet |
| Gamma, GEX-Betrag, Walls | eigene Berechnung aus IV und OI | berechnet |
| Netto-GEX, Regime, Flip | eigene Berechnung **unter Dealer-Annahme** | Schätzung |
| Perp-Kerzen, Trades, Orderbuch, OI, Funding | OKX öffentliche REST-Endpunkte | beobachtet |
| Liquidationen | OKX `liquidation-orders` | beobachtet; Adapter vorhanden, ungenutzt |
| Historische Optionsdaten | kostenlos nur lückenhaft; Tardis, Amberdata, Laevitas kostenpflichtig | **nicht beschafft**; das System sammelt ab Start selbst |

## Unterschiede zum Index-Setup des Interviews

| Interview (SPX/NDX → NQ) | Krypto | Umgang |
|---|---|---|
| Börsenzeiten, Eröffnung 09:30 ET | 24/7 | Handelsfenster als Hypothese: 08:00–10:00 UTC (nach Tagesverfall), 13:30–15:30 UTC (US-Eröffnung) |
| 0DTE mit ~60 % Volumenanteil | Tagesverfälle 08:00 UTC, deutlich geringerer Anteil | Laufzeitfilter `max_dte_days: 7` |
| Hedging im Future derselben Börsenfamilie | Hedging über Perps mehrerer Börsen | Levels per Preisverhältnis auf den OKX-Perp umgerechnet |
| Kunden überwiegend Absicherer | gemischt: Call-Overwriting, spekulative Call-Käufe | Dealer-Szenario umschaltbar, Sensitivität je Signal |
| Kosten ≈ 1 Tick | Taker-Roundtrip 0,10 % + Slippage/Spread | siehe unten |
| OPEX, Triple Witching, VIX-Verfall | Monats-/Quartalsverfall am letzten Freitag | kein Handel am großen Verfallstag |

## Wichtigster Befund: Kosten gegen Stop-Abstand

Der Interviewpartner riskiert 30–50 NQ-Ticks (≈ 0,03–0,06 % des Kurses) bei Kosten von etwa einem Tick. Auf OKX-Perps kostet ein Taker-Roundtrip mit den vorgegebenen Gebühren 0,10 %, mit Slippage und halbem Spread rund 0,15 %. Damit gilt:

- Ein Stop im Abstand von 0,05 % verliert tatsächlich etwa 0,20 % – die Kosten sind größer als der Stop.
- Die Positionsgröße rechnet diese Kosten ein. Bei engen Stops begrenzt meist die Obergrenze des Positionswerts (40 % des Kapitals), nicht das Risikobudget; das tatsächliche Risiko liegt dann unter 0,5 %.
- Ein 2R-Ziel übersteht die Kosten erst ab etwa 0,35 % Stop-Abstand. Die Signalbewertung verwirft Setups mit Netto-Chance-Risiko < 1,2 automatisch.
- Folge: In ruhigen Phasen wird Strategie B selten handeln. Das „1:10"-Profil aus dem Interview ist auf Krypto-Perps so nicht übertragbar.

Das ist eine Rechenfolge aus den Gebühren, kein Backtest-Ergebnis.
