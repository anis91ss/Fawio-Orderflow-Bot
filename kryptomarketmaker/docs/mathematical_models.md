# Mathematische Modelle

Implementierung: `src/crypto_market_maker_ai/options/black.py`, `options/gex.py`. Tests: `tests/test_black.py`, `tests/test_gex.py`.

## 1. Preismodell: Black-76 auf den Forward

Gewählt, weil OKX und Deribit Optionen gegen den Forward/Future der jeweiligen Laufzeit bewerten und die Börsen selbst Forward (`fwdPx`, `underlying_price`) und Mark-IV liefern. Zins `r = 0` als Standard (die Basis steckt im Forward).

| Symbol | Bedeutung | Einheit |
|---|---|---|
| F | Forward-Preis | Quote-Währung je 1 Coin (USD/USDC) |
| K | Strike | wie F |
| T | Restlaufzeit, ACT/365 | Jahre; Untergrenze 5 Minuten |
| σ | implizite Volatilität | annualisiert, 1.0 = 100 % |

```
d1 = (ln(F/K) + σ²T/2) / (σ√T)        d2 = d1 − σ√T
Call  = e^(−rT) · (F·N(d1) − K·N(d2))
Put   = e^(−rT) · (K·N(−d2) − F·N(−d1))
Delta_Call = e^(−rT)·N(d1)             Delta_Put = e^(−rT)·(N(d1) − 1)
Gamma = e^(−rT)·n(d1) / (F·σ·√T)       (Call = Put)     Einheit: 1/Quote-Währung
Vega  = e^(−rT)·F·n(d1)·√T             je 1.00 σ
```

Implizite Volatilität: Bisektion auf dem Black-76-Preis, `None` außerhalb der Arbitragegrenzen. Im Betrieb wird die Mark-IV der Börse verwendet; die eigene IV-Funktion dient zur Gegenprüfung.

**Inverse Optionen** (BTC/ETH auf OKX und Deribit, Prämie in Coin): Für das Hedging des Dealers ist das prämienbereinigte Delta maßgeblich, `Delta_PA = Delta − Preis/F` (`premium_adjusted_delta`). Für GEX wird das BS-Gamma verwendet – übliche Näherung, dokumentierte Einschränkung.

**Lineare Optionen** (SOL/XRP auf Deribit, USDC): Black-76 ohne Anpassung.

Modellgrenzen: konstante Volatilität je Strike, keine Sprünge, kein Smile-Dynamikmodell. Das Modell dient zur Lokalisierung von Gamma-Konzentrationen, nicht zur Bewertung.

## 2. Gamma Exposure

Für jede Optionsserie *i*:

```
GEX_i = s_i · Γ_i · OI_i · S² · 0.01
```

- `Γ_i` Gamma [1/USD], `OI_i` Open Interest **in Coins** (OKX `oiCcy`, Deribit `open_interest`), `S` Spot/Index der Optionsbörse [USD].
- Ergebnis: USD-Delta, das bei **1 % Kursbewegung** nachgehedgt werden müsste.
- Herleitung: ΔDelta je Coin = Γ·0,01·S; × OI Coins × S ⇒ USD.
- Kontraktgrößen werden nicht fest verdrahtet: OI kommt direkt in Coins. Deribit-Multiplikatoren (SOL 10, XRP 1000) betreffen nur die Ordergröße, nicht das gemeldete OI. **Offen:** am Live-System gegenprüfen (`check-instruments`).

## 3. Vorzeichenkonvention – die zentrale Annahme

`s_i` ist das Vorzeichen aus **Dealersicht**. Es ist **nicht beobachtbar**: Open Interest sagt nicht, wer long ist. Jede vorzeichenbehaftete Größe trägt deshalb den Szenarionamen und `is_assumption = True`.

| Szenario | Calls | Puts | Unterstellung |
|---|---|---|---|
| `classic` (Standard) | + | − | Kunden verkaufen Calls, kaufen Puts (Aktienindex-Konvention) |
| `dealer_short_all` | − | − | Kunden kaufen alles (entspricht der Erzählung im Interview) |
| `dealer_long_all` | + | + | Kunden verkaufen alles (Yield-Strategien) |

Unabhängig vom Szenario sind: Lage der Walls, Betrag der Gamma-Konzentration. Szenarioabhängig sind: Netto-GEX, Regime, Gamma Flip.

## 4. Abgeleitete Größen

- **Call Wall / Put Wall:** Strike mit dem größten Call- bzw. Put-GEX-Betrag (`wall_metric: gamma`) oder größtem OI (`wall_metric: oi`).
- **Wall-Anteil:** Anteil des Wall-Strikes am gesamten Call- bzw. Put-Gamma (Dominanzmaß).
- **Netto-GEX / Regime:** Summe der vorzeichenbehafteten GEX; `POSITIVE`/`NEGATIVE` im gewählten Szenario, `UNKNOWN` ohne Daten.
- **Gamma Flip:** Kursniveau, an dem das Netto-GEX das Vorzeichen wechselt. Berechnung: Netto-GEX auf einem Kursraster ±20 % (80 Schritte) neu bewerten – IV je Strike konstant, Forward proportional verschoben –, lineare Interpolation, dem Spot nächstgelegene Nullstelle. `None`, wenn kein Vorzeichenwechsel existiert.
- **Signifikante Levels:** Strikes mit ≥ 35 % des größten Gamma-Betrags (Ziele für Take-Profit).
- **Verfallsgewichtung:** Gamma gewichtet kurze Laufzeiten bereits mit 1/√T. Zusätzlich: Laufzeitfilter `max_dte_days` (Standard 7) und optional `exp_decay` (Halbwertszeit 7 Tage; Erweiterung D).
- **Übertragung auf den Perp:** Levels × (Perp-Preis / Index der Optionsbörse), analog zur NDX→NQ-Umrechnung im Interview.

## 5. Sensitivitätsanalyse

`gex.sensitivity()` rechnet Walls, Flip, Netto-GEX und Regime neu für: IV ±20 % (relativ), Spot ±1 %, alle alternativen Dealer-Szenarien. Ergebnis-Flags:

- `walls_stable` – Walls unverändert unter IV-/Spot-Variation
- `regime_stable_bumps` – Regime unverändert unter IV-/Spot-Variation
- `regime_scenario_dependent` – Regime hängt von der nicht beobachtbaren Dealer-Annahme ab

Die Flags gehen in den Signal-Score ein und werden mit jedem Trade gespeichert.

## 6. Marktstruktur-Kennzahlen (`market_structure/structure.py`)

- ATR(14): Mittel der True Range. Steigung: Kursänderung je Bar in ATR-Einheiten.
- Realisierte Volatilität: Standardabweichung der Log-Renditen; Expansion = RV(10)/RV(60).
- Volumen-z-Score des letzten Bars gegen die 30 vorherigen.
