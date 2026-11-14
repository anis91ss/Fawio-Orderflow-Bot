# Strategieregeln

Beide Strategien sind reine Funktionen `evaluate(Context, params) -> Signal` ohne I/O und ohne Sprachmodell. Sie sind einzeln schaltbar (`enabled`), führen getrennte Positionen und werden getrennt ausgewertet. Alle Schwellenwerte sind **Entwicklungsstandards, nicht optimiert und nicht validiert**. ATR = ATR(14) auf 1-Minuten-Kerzen.

## Gemeinsame No-Trade-Bedingungen

1. Keine nutzbaren Optionsdaten für den Coin → `NO_TRADE`, `data_inactive = True` (z. B. ZEC).
2. Optionsdaten fehlerhaft oder älter als 20 min.
3. Weniger Kerzen als nötig oder ATR nicht berechenbar.
4. Außerhalb der Handelsfenster (nur wenn `use_sessions`).
5. Großer Verfallstag (letzter Freitag im Monat), wenn `skip_major_expiry_day`.
6. Nach dem Signal: Netto-Chance-Risiko < 1,2 oder Score < 50 (Signal Evaluation).
7. Nach dem Signal: Risikoprüfung schlägt fehl (siehe `risk_management.md`).

## Strategie A – Gamma-Wall-Reversal

Grundlage: Interview (Kategorie A), Schwellen Kategorie D. Long an der Put Wall, Short spiegelbildlich an der Call Wall.

| Schritt | Regel (Long; Short gespiegelt) | Parameter |
|---|---|---|
| Level | Put Wall vorhanden, Anteil am Put-Gamma ≥ 12 % | `min_wall_share` |
| Annäherung | Kurs kam von oberhalb; in den letzten 6 Bars Tief ≤ Wall + 0,25 ATR | `touch_lookback`, `touch_tol_atr` |
| Level gebrochen | Tief mehr als 1,5 ATR unter der Wall → kein Trade | `max_pierce_atr` |
| Einstufung | Annäherungstempo über 5 Bars bis zur ersten Berührung; ≥ 0,6 ATR/Bar = steil | `steep_slope` |
| Bestätigung flach | letzter Bar schließt über der Wall und über seinem Open (Abweisungskerze) | – |
| Bestätigung steil | Berührung liegt zurück und die letzten 2 Bars schließen über der Wall (Level zurückerobert) | `reclaim_bars` |
| Kein Nachlaufen | Schluss höchstens 1 ATR über der Wall | `max_entry_dist_atr` |
| Orderflow | optional Pflicht: Trade-Imbalance ≥ +0,05; sonst nur Score-Beitrag | `require_orderflow` |
| Einstieg | Schlusskurs des Signalbars; Ausführung am nächsten Bar | `execution.entry_order` |
| Stop-Loss | Tief der letzten 6 Bars − 0,25 ATR; mindestens 0,5 ATR Abstand; über 1,2 % Abstand → kein Trade | `stop_buffer_atr`, `min_stop_atr`, `max_stop_pct` |
| Take-Profit 1 | nächstes signifikantes Gamma-Level ≥ 1,5 ATR entfernt; 50 % schließen, Stop auf Einstand | `min_target_atr`, `tp1_fraction` |
| Take-Profit 2 | übernächstes Level; gibt es keins, wird bei TP1 alles geschlossen | – |
| Kein Ziel | kein Trade (R-Multiple-Ersatz nur mit `allow_r_fallback`) | – |
| Invalidierung | Put Wall rückt um > 0,1 % nach unten → Marktausstieg | `wall_shift_tol_pct` |
| Zeitstopp | 180 Bars | `max_hold_bars` |
| Handelsfenster | 08:00–10:00 und 13:30–15:30 UTC | `sessions` |

**Regimefilter – bewusste Entscheidung.** `regime_filter` kennt `ANY` (Standard), `NON_NEGATIVE`, `POSITIVE`. Standard ist `ANY`, weil
- das Interview nicht nach Gamma-Regime filtert, sondern mit Gewinnmitnahmen am Strike argumentiert;
- unter der Annahme `classic` eine Put Wall typischerweise **im negativen Gamma** liegt (Dealer short Puts). Ein Filter `NON_NEGATIVE` würde Long-Reversals an Put Walls fast immer blockieren und nur Shorts an Call Walls zulassen. Das zeigte sich im ersten Integrationstest.

Das Regime wird stattdessen mit jedem Trade gespeichert, sodass die spätere Auswertung je Regime zeigt, ob ein Filter gerechtfertigt wäre.

## Strategie B – Gamma-Driven-Breakout

Grundlage: **nicht aus dem Interview**, sondern Hypothese (C) aus der Negative-Gamma-Mechanik mit eigenen Regeln (D).

| Schritt | Regel | Parameter |
|---|---|---|
| Regime | Szenario-Regime am aktuellen Kurs `NEGATIVE` (Schnappschuss-Regime, invertiert falls der Kurs seither den Flip gekreuzt hat) | `require_negative_gamma` |
| Level | Gamma Flip, Call Wall, Put Wall oder signifikanter Strike | – |
| Durchbruch | Vorbar schließt diesseits, letzter Bar schließt 0,3–2,0 ATR jenseits | `break_atr`, `max_extension_atr` |
| Momentum | Steigung ≥ 0,4 ATR/Bar in Ausbruchsrichtung; Ausbruchsbar schließt in Richtung | `min_slope` |
| Volumen | z-Score ≥ 1,5 | `min_volume_z` |
| Volatilität | RV(10)/RV(60) ≥ 1,2 | `min_vol_expansion` |
| Orderflow | optional Pflicht: Imbalance ≥ 0,1 in Richtung | `require_orderflow` |
| Einstieg | in Ausbruchsrichtung, Schlusskurs des Signalbars | – |
| Stop-Loss | Level ∓ 0,8 ATR (zurück im Level); über 1,5 % Abstand → kein Trade | `stop_atr`, `max_stop_pct` |
| Take-Profit | nächstes signifikantes Level in Richtung; sonst 3R (Flag `TP_R_FALLBACK`, Score −10) | `fallback_r` |
| Invalidierung | Schluss > 0,2 ATR zurück durchs Level (Fehlausbruch) → Marktausstieg | `reentry_atr` |
| Zeitstopp | 120 Bars | `max_hold_bars` |

Fehlt eine der Kennzahlen (z. B. Volumen-z bei konstantem Volumen), ist das Ergebnis `NO_TRADE`.

Hinweis: Unter `classic` ergibt sich negatives Gamma praktisch nur unterhalb des Flips – Long-Ausbrüche über die Call Wall entstehen dann kaum. Mit `dealer_short_all` sind beide Richtungen möglich. Das ist eine Folge der Annahme, kein Marktbefund.

## Signalbewertung (`signals/evaluator.py`)

Deterministischer Score 0–100; Gewichte sind Setzungen (D), damit später geprüft werden kann, ob der Score überhaupt Vorhersagewert hat.

| Komponente | Punkte |
|---|---|
| Level-Qualität (Wall-Anteil, gedeckelt bei 40 %) | 0–25 |
| Walls stabil unter IV-/Spot-Variation | 15 |
| Regime unabhängig von der Dealer-Annahme | 10 |
| Orderflow bestätigt / unbekannt / widerspricht | 15 / 5 / 0 |
| Netto-Chance-Risiko nach Kosten (3,0 = volle Punkte) | 0–25 |
| Aktualität der Optionsdaten (≤ 5 min / ≤ 15 min) | 10 / 5 |
| R-Multiple-Ersatzziel | −10 |

Netto-Chance-Risiko = (Ertrag bis TP1 − Kosten im Gewinnfall) / (Stopabstand + Kosten im Verlustfall), mit Gebühren, Slippage und halbem Spread.

## Nicht umgesetzt

- Skew-/Surface-Signale und „Convexity-Levels" (im Interview keine reproduzierbare Regel; proprietäre Daten).
- Charm/Vanna-Effekte.
- Liquidationsdaten als Signal (Adapter vorhanden, ungenutzt).
