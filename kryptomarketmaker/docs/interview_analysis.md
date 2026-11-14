# Interview-Analyse

Quelle: YouTube-Transkript `35cyqDz-ej8` (Chart Fanatics, ca. 2:28 h). Zeitstempel in Klammern.
Das Transkript ist maschinell erstellt; Eigennamen sind teils entstellt (z. B. „guess what bot", „Gazbot" = Gexbot; „bana" = Vanna; „cold wall" = Call Wall). Aussagen sind sinngemäß wiedergegeben.

Kategorien: **A** = im Interview tatsächlich beschrieben · **B** = etablierte Mathematik/Marktmechanik · **C** = unbewiesene Hypothese · **D** = eigene technische Erweiterung.

## 1. Wer spricht – und was folgt daraus

- „Freddy", nach eigener Angabe ~20 Jahre Marktteilnehmer, Market Maker für **FX-Outrights/Swaps** bei einer Investmentbank in London (06:55, 39:51), seit ca. 3,5 Jahren Retail-Trader (54:17).
- Er war **kein Options-Market-Maker**. Die Options-Mechanik stammt aus seiner Analogie zum Delta-Hedging von FX-Derivaten (40:20–42:14) und aus der Arbeit mit dem Tool Gexbot (1:13:26).
- Er handelt **NQ-Futures** anhand von **SPX-/NDX-Optionslevels** (1:25:38, 1:43:11, 1:54:16). Krypto kommt im Interview nicht vor.
- Interessenlage: Er verkauft Kurse und bewirbt Gexbot mit Rabattlink (2:27:50–2:28:40).

## 2. Behauptete Kennzahlen (nicht übernommen)

| Aussage | Stelle | Bewertung |
|---|---|---|
| Trefferquote 75 % | 00:00, 1:29:02, 1:47:29, 1:51:13 | **C** – kein Datennachweis im Interview |
| 1–2 Gelegenheiten pro Tag, manchmal keine | 00:11, 1:29:27, 1:50:57 | A (Selbstauskunft) |
| „ein Stop-Loss alle zwei bis drei Wochen" | 2:08:46 | **C** – passt rechnerisch nicht zu 75 % bei 1–2 Trades/Tag (das ergäbe mehrere Verlusttrades pro Woche) |
| Risiko 30–50 Ticks, Ziel 300–800 Ticks (≈ 1:10) | 1:24:37, 1:53:15, 2:08:13 | A als Beschreibung; Ergebnisbeispiele sind ausgewählte Einzeltrades |

Diese Zahlen werden im System **nirgends** als Parameter oder Erwartungswert verwendet.

## 3. Marktmechanik laut Interview

| Thema | Aussage (sinngemäß) | Stelle | Kat. |
|---|---|---|---|
| Rolle der Market Maker | Stellen Liquidität, verdienen den Spread, nehmen keine Richtungsposition, können Flow nicht ablehnen | 16:26–19:11 | A/B |
| Delta-Hedging | MM, der einen Call verkauft hat, kauft Futures in Höhe des Deltas, um delta-neutral zu sein | 24:44–27:13 | A/B |
| Gamma | Änderung des Deltas je Kursänderung; wird in Dollarbeträge umgerechnet; bei steigendem Kurs muss der Short-Call-MM nachkaufen | 28:26–30:10, 37:58–39:31 | A/B |
| Selbstverstärkung | Kauf bewegt den Kurs, Delta ändert sich, weiterer Kauf – „Schneeball" | 44:28–45:25 | A (für Short-Gamma B) |
| Zero-DTE | Verfall am selben Tag; ~60 % des SPX-Volumens; MM muss sehr schnell hedgen („F1-Auto") | 06:11–08:01, 59:00–1:01:48 | A; Marktanteil nicht geprüft |
| Delta/Gamma nahe Verfall | Delta-Kurve wird steiler, Gamma-Profil spitz (leptokurtisch) | 1:07:05–1:10:55 | B |
| Charm, Vanna | Erwähnt; für längere Laufzeiten/OPEX wichtig (Pin-Effekt); er handelt sie nicht | 46:03–49:19 | A |
| Net Gamma in USD | Beispiel: 1 % Bewegung ⇒ ~7 Mrd. USD Hedgingbedarf | 1:37:31–1:38:07 | A (Tool-Anzeige) |
| Volatility Surface | IV × Strike × Zeit; Optionskäufe erzeugen IV-„Spitzen", die den Kurs anziehen und dann abweisen; Verkäufe erzeugen „Taschen", durch die der Kurs läuft | 1:17:35–1:22:11 | A; Wirkung **C** |
| Skew | Schnitt durch die Surface; nutzt ihn als Hinweis, dass der Kurs nicht weiter fällt | 35:22–36:39, 2:18:15 | A, aber **ohne handelbare Regel** |
| IV und Dealer-Position | Dealer senken IV dort, wo sie long Delta sind; Kurs tendiert zu „billigen" Optionen | 58:10–58:50 | **C** |
| Stabilisierung | 0DTE habe Märkte eher stabilisiert als volatiler gemacht | 08:20–08:50 | **C** |

## 4. Die tatsächlich beschriebene Handelsstrategie (Kategorie A)

**Levels**
- Put Wall / Call Wall = größte Put- bzw. Call-Gamma-Konzentration („max put gamma", gestrichelte Linie) (1:28:09–1:29:02). Er handelt nur das größte Level (1:53:54, 1:56:01).
- Zusätzlich Open-Interest-Sicht über 90 Tage, um die Gesamtpositionierung zu sehen; funktioniere vor allem in den ersten zwei Handelsstunden (1:54:16–1:54:52, 2:00:38–2:01:04).
- Levels seien „Magnete und Abweisungen" (1:47:48–1:48:18, 2:04:37).
- Levels aus SPX/NDX werden auf den Future (NQ) umgerechnet (1:43:28, 1:54:16).

**Begründung der Umkehr am Level** (1:30:10–1:41:29): Der Optionshalter nimmt am Strike Gewinne mit (Gamma-Maximum, abnehmende Konvexität dahinter, Zeitwertverfall). Schließt er, löst der MM seinen Futures-Hedge auf – das treibt den Kurs zurück. Das ist ein **Gewinnmitnahme-Argument**, kein „Positive-Gamma-Regime"-Argument.

**Einstieg**
- Nichts tun, bis der Kurs das Level erreicht (1:52:54, 1:54:52–1:55:54).
- Steile, schnelle Annäherung: Level wird voraussichtlich durchstoßen → warten, bis es zurückerobert ist (1:44:27–1:44:46, 1:50:01).
- Flache Annäherung: Level hält eher → Einstieg am Level (1:45:09).
- Unter dem Level → bei Rücklauf verkaufen; über dem Level → kaufen; die Levels seien überwiegend Umkehrpunkte (1:57:37–1:58:41).
- Orderflow als Bestätigung: große Trades/Absorption am Level (2:12:54–2:14:33).

**Stop** – strukturell knapp hinter dem Tief/Hoch, 30–50 NQ-Ticks; „wenn es läuft, muss es laufen – sonst raus" (1:24:37–1:25:14, 1:44:46–1:45:09).

**Ausstieg** – nächstes großes Level als Ziel (1:56:21–1:57:01); mit zwei Kontrakten: einen am Ziel schließen, den anderen auf Break-even absichern (1:46:43–1:47:07).

**Invalidierung** – Wird das Level durch ein neues Maximum ersetzt, auf das neue Level warten (1:48:18–1:48:36, 1:52:15–1:52:54).

**Handelszeit** – nur die ersten zwei Stunden nach US-Eröffnung (47:29–48:46).

**Kein Handel** – OPEX, Triple Witching (dort kein 0DTE-Vorteil), VIX-Verfall (Trendtage), Quartalsroll des JPM-Collar-Fonds (2:20:31–2:23:00). Nach einem Stop-Loss hört er für den Tag auf (2:08:46–2:09:10).

**„Convexity-Levels"** (2:00:06–2:03:49): proprietäre Gexbot-Darstellung gekaufter/verkaufter Volatilität; er handelt von „positiver zu positiver Konvexität". Aus öffentlichen Daten nicht reproduzierbar → nicht umgesetzt.

## 5. Was im Interview **nicht** vorkommt

| Vom Auftrag verlangt | Befund |
|---|---|
| Gamma Flip | Wird nicht erwähnt. Umsetzung beruht auf B (Nullstelle des Netto-GEX) |
| Positives/negatives Gamma-Regime als Filter | Nicht als Regel beschrieben |
| Breakout-Strategie | **Nicht Teil seiner Strategie.** Anknüpfungspunkte nur: Schneeball-Effekt (44:28), steile Bewegungen durchstoßen Levels (1:44:34), Trendtage bei VIX-Verfall (2:22:05) |
| Konkrete Skew-/Surface-Regeln | Keine; für später angekündigt (2:18:47) |
| Kryptomärkte | Keine Aussage |
| Dealer-Vorzeichen | Unterstellt durchgehend, dass der Kunde Optionen kauft und der MM short ist; keine Datenbasis genannt |

## 6. Zuordnung zur Umsetzung

| Baustein | Kategorie | Modul |
|---|---|---|
| Walls als größte Gamma-/OI-Konzentration | A | `options/gex.py` |
| Warten aufs Level, flach/steil, Rückeroberung, Strukturstopp, Ziel = nächstes Level, Teilgewinn + Break-even, Level-Verschiebung | A | `strategies/gamma_wall_reversal.py`, `paper_trading/engine.py` |
| Kein Handel am großen Verfallstag | A (übertragen) | `market_structure/structure.py` |
| Black-76, Delta, Gamma, GEX in USD je 1 % | B | `options/black.py`, `options/gex.py` |
| Gamma Flip, Regime-Label | B + Szenarioannahme | `options/gex.py` |
| Dealer-Vorzeichen („classic" u. a.) | **C** – explizite, umschaltbare Annahme | `options/gex.py` |
| Gamma-Driven-Breakout komplett | **C/D** | `strategies/gamma_breakout.py` |
| ATR-Toleranzen, Schwellen, Score-Gewichte, Sessions für Krypto | D | `config/strategies.yaml` |
