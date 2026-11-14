# Marktmechanik

Kategorien wie in `interview_analysis.md`: **B** etabliert, **C** Hypothese.

## Gesichert (B)

1. **Delta-Hedging.** Ein Market Maker, der Optionen ohne Richtungsmeinung hält, neutralisiert sein Delta im Basiswert (Future/Perp).
2. **Gamma bestimmt die Hedge-Richtung.**
   - *Long Gamma:* Delta steigt mit dem Kurs → Dealer verkauft in steigende und kauft in fallende Kurse. Wirkt dämpfend.
   - *Short Gamma:* Dealer kauft in steigende und verkauft in fallende Kurse. Wirkt verstärkend.
3. **Gamma konzentriert sich** am Geld und kurz vor Verfall (Gamma ∝ 1/(S·σ·√T)). Kurzläufer dominieren das Hedging pro Kursbewegung.
4. **Hedgingbedarf je 1 % Bewegung** = Γ · OI · S² · 0,01 (siehe `mathematical_models.md`).
5. **Gamma Flip** ist rechnerisch die Nullstelle des Netto-Gamma einer *gegebenen* Dealer-Position.

## Nicht gesichert (C)

| Hypothese | Warum unsicher |
|---|---|
| Dealer-Vorzeichen (wer ist long?) | Aus Open Interest nicht ableitbar; braucht Trade-Richtungsdaten oder Annahmen |
| Walls wirken als Umkehrpunkte | Im Interview behauptet, ohne Daten; für Krypto unbelegt |
| Hedging-Flows sind groß genug, um Perp-Preise zu bewegen | Krypto-Optionsmarkt ist klein gegenüber Perp-Volumen; am ehesten bei BTC/ETH plausibel |
| Gewinnmitnahme am Strike löst Gegenbewegung aus | Verhaltensannahme über Optionshalter |
| Negative-Gamma-Durchbrüche beschleunigen | Mechanik plausibel, Stärke und Handelbarkeit nach Kosten unbelegt |
| IV-Spitzen ziehen den Kurs an, IV-Taschen lassen ihn durch | Bildhafte Darstellung im Interview, keine prüfbare Definition |

## Folge für das System

- Vorzeichenbehaftete Größen sind immer als Szenario gekennzeichnet; Walls (vorzeichenfrei) tragen Strategie A.
- Das Regime wird je Trade gespeichert, damit die Paper-Daten zeigen, ob es Erklärungswert hat.
- Das System behauptet keinen Vorteil. Es schafft die Infrastruktur, um die Hypothesen zu prüfen.
