# Risikomanagement

Konfiguration: `config/risk.yaml`, `config/fees.yaml`. Code: `risk/sizing.py`, `risk/fees.py`. Tests: `tests/test_fees_risk.py`.

## Standardwerte (Entwicklungsstandards)

| Parameter | Wert |
|---|---|
| Virtuelles Startkapital | 10.000 USDT |
| Hebel | 1× |
| Risiko je Trade | 0,5 % des aktuellen Kapitals, einschließlich Gebühren und Ausführungskosten |
| Maximaler Tagesverlust | 2 % des Kapitals zu Beginn des UTC-Tages |
| Offene Positionen | höchstens 5 |
| Positionswert | höchstens 40 % des Kapitals je Position, 100 % insgesamt |
| Modus | `paper` (einziger zulässiger Wert) |

## Gebühren

| Markt | Maker | Taker |
|---|---|---|
| OKX Spot | 0,08 % | 0,10 % |
| OKX Perpetual | 0,02 % | 0,05 % |

- Berechnung je Ausführung auf dem tatsächlich simulierten Wert `Menge × Ausführungspreis`, getrennt für Einstieg und Ausstieg.
- Alle vier Kombinationen sind abgedeckt. Bei 1.000 USDT: Maker/Maker 0,40 · Maker/Taker 0,70 · Taker/Maker 0,70 · Taker/Taker 1,00 USDT.
- Ein Limit-Auftrag ist nur Maker, wenn er im Buch ruht. Kreuzt er den Markt, wird er als Taker ausgeführt; mit `post_only` wird er abgelehnt (`classify_limit`).
- Mit `OKX_API_KEY`, `OKX_API_SECRET`, `OKX_API_PASSPHRASE` in der Umgebung (Nur-Lese-Schlüssel) ersetzt `/account/trade-fee` die Standardwerte; die Quelle steht in jedem Trade. Ohne Schlüssel gelten die Standardwerte. **Live nicht getestet.**

## Positionsgröße

```
Abstand        = |Einstieg − Stop|
Kosten je Coin = Ausführung Einstieg + Ausführung Stop + Gebühr Einstieg + Gebühr Stop (Taker)
Ausführung     = Preis × (Slippage + Spread/2)        nur bei Taker-Ausführung
Menge          = Kapital × Risikoanteil / (Abstand + Kosten je Coin)
Menge          = min(Menge, Kapital × Hebel × max_notional_frac / Einstieg)
Kontrakte      = abrunden(Menge / ctVal, lotSz)
```

`NO_TRADE`, wenn: Instrumentdaten fehlen oder nicht `live` · Eingaben nicht endlich · Stop auf der falschen Seite · Größe unter `minSz`. Kontraktgröße, Lot und Mindestgröße kommen ausschließlich von der Börse.

## Limits vor jeder Order (`check_new_trade`)

1. Realisierter Tagesverlust ≥ 2 % → kein neuer Trade bis zum nächsten UTC-Tag.
2. Realisierter Tagesverlust + Risiko offener Positionen und Orders + Risiko des neuen Trades > 2 % → abgelehnt. Tagesgewinne erhöhen das Limit nicht.
3. Anzahl offener Positionen und Gesamtpositionswert.
4. Nicht berechenbarer Zustand → abgelehnt.

Es gibt keinen Parameter, der diese Prüfungen abschaltet.

## Stop-Loss und Take-Profit

Dynamisch aus Struktur und ATR, siehe `strategy_rules.md`. Der Stop ist immer eine Taker-Ausführung mit Slippage; bei Kurslücken wird zum Eröffnungskurs des Bars ausgeführt. Der Verlust kann das geplante Risiko daher überschreiten.

## Bekannte Grenzen

- Funding wird im Risikobudget nicht vorab berücksichtigt (wird bei Fälligkeit gebucht).
- Keine Korrelationsbegrenzung zwischen Coins.
- Das Tageslimit gilt je UTC-Tag, nicht rollierend.
