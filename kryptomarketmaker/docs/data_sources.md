# Datenquellen

**Live-Status: nicht verifiziert.** Die Entwicklungsumgebung erreichte weder `okx.com` noch `deribit.com`. Endpunkte und Feldnamen folgen der OKX-v5- bzw. Deribit-v2-Dokumentation; die Parser sind mit nachgebildeten Antworten getestet (`tests/test_data.py`). Erster Schritt am Zielsystem: `check-instruments`.

## OKX v5 (öffentlich, ohne Schlüssel)

Basis-URL konfigurierbar (`config/instruments.yaml`, Standard `https://www.okx.com`). Antwortformat `{"code":"0","msg":"","data":[...]}`; `code != "0"` wird als Fehler behandelt.

| Zweck | Endpunkt | Felder |
|---|---|---|
| Instrument | `GET /api/v5/public/instruments?instType=SWAP&instId=` | `ctVal`, `ctMult`, `tickSz`, `lotSz`, `minSz`, `state` |
| Options-Underlyings | `GET /api/v5/public/underlying?instType=OPTION` | Liste |
| Serverzeit | `GET /api/v5/public/time` | `ts` |
| Ticker | `GET /api/v5/market/ticker` | `last`, `bidPx`, `askPx` |
| Kerzen | `GET /api/v5/market/candles?bar=1m&limit=300` | `[ts,o,h,l,c,vol,volCcy,volCcyQuote,confirm]` |
| Trades | `GET /api/v5/market/trades` | `side`, `sz` |
| Orderbuch | `GET /api/v5/market/books?sz=20` | `bids`, `asks` |
| Open Interest | `GET /api/v5/public/open-interest` | `oi`, `oiCcy` |
| Funding aktuell / Historie | `GET /api/v5/public/funding-rate`, `/funding-rate-history` | `fundingRate`, `realizedRate`, `fundingTime` |
| Optionskennzahlen | `GET /api/v5/public/opt-summary?instFamily=` | `markVol`, `fwdPx`, `deltaBS`, `gammaBS` |
| Liquidationen | `GET /api/v5/public/liquidation-orders` | `details[].bkPx`, `sz`, `side` |
| Kontogebühren (optional, authentifiziert, nur lesend) | `GET /api/v5/account/trade-fee` | `makerU`, `takerU` |

Volumeneinheit: Bei Swaps ist `vol` in Kontrakten, `volCcy` in Coins; bei Spot ist `vol` bereits in Coins. Der Adapter normalisiert auf Coins.

## Deribit v2 (öffentlich, ohne Konto, kostenlos)

`GET /api/v2/public/get_book_summary_by_currency?currency=<BTC|ETH|USDC>&kind=option` → `instrument_name`, `mark_iv` (in %), `underlying_price`, `open_interest`, `volume`. SOL und XRP liegen unter `currency=USDC` mit Präfix `SOL_USDC-` bzw. `XRP_USDC-`; Dezimalstrikes sind mit `d` kodiert (`2d35`). Verfall 08:00 UTC.

## Robustheit

- Rate-Limit: Mindestabstand 0,25 s je Client (OKX erlaubt für die genutzten Endpunkte 10–20 Anfragen je 2 s).
- Wiederholung mit exponentiellem Backoff bei Netzwerkfehlern und HTTP 429/5xx (4 Versuche); 4xx ohne Wiederholung.
- Jeder Fehler wird zu `DataError`; der Zyklus des betroffenen Coins endet ohne Aktion.
- Validierung: OHLC-Konsistenz, positive endliche Werte, Bar-Raster, streng steigende Zeitstempel, Lücken, Aktualität, Zukunftszeitstempel, Uhrenabweichung; Optionskette: Mindestanzahl, Calls und Puts, Aktualität, konsistente Forwards.
- Orderflow ist optional: fehlende Teile bleiben `None`.

## Lokale Speicherung

SQLite (`data/paper.sqlite`, nicht in Git): `candles`, `gex_snapshots`, `signals`, `orders`, `positions`, `ledger`, `trades`, `funding_applied`, `kv`.

## Kostenpflichtige Anbieter (nur dokumentiert, nicht abonniert)

Tardis.dev (historische Options-Ticks und OI), Amberdata, Laevitas, Gexbot. Nutzen: historische GEX-Rekonstruktion und Trade-Richtung zur Schätzung der Dealer-Position. Freigabe wäre nötig.

## Offene Punkte

1. Live-Bestätigung aller Endpunkte, Feldnamen und Instrumente (insbesondere `ZEC-USDT-SWAP`, OKX-Optionsfamilien, Einheit von Deribit-`open_interest` bei linearen Optionen).
2. Regionale Verfügbarkeit von OKX-Derivaten für das eigene Konto.
3. Rohe Optionsketten werden noch nicht archiviert (nur Level-Schnappschüsse).
4. Kein WebSocket; Orderbuch und Trades sind Stichproben je Zyklus.
