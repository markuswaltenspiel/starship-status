# Starship-Prognose

Auswertung des Starship-Programms und Prognose der nächsten Starts. Läuft ohne KI und ohne eigenen Server.

**Ansicht:** https://markuswaltenspiel.github.io/starship-status/

## So läuft es

GitHub Actions startet stündlich `src/run.py` (GitHub verschiebt oder überspringt geplante Läufe gelegentlich). Das Programm holt die Daten, rechnet die Prognose,
ergänzt das Log und veröffentlicht die Seite. Fällt eine Quelle aus, nutzt es den letzten Stand und zeigt eine Warnung.
Das Veröffentlichen läuft als eigener Job `deploy` mit einem zweiten Versuch nach einer Minute: Im selben Job fand `deploy-pages` das eben hochgeladene Artefakt gelegentlich noch nicht (November 2026, vier Fehlschläge in einer Woche).
Fehlgeschlagene Läufe meldet der Workflow `wochenbericht.yml` montags um 06:30 UTC gesammelt als Issue, nur wenn es in den 7 Tagen davor welche gab.
Checkliste, TFRs, FAA-Betriebsplan, SpaceX-Termin, Starbase-Sperrungen, Launch Library und Feed kommen bei jedem Lauf; die NextSpaceflight-Fahrzeugseiten alle 3 Stunden,
die Wikipedia-Zieldaten alle 2, Wikipedia-Fahrzeuglisten und FAA-Mitteilungen alle 6, Artemis alle 12 Stunden (Zeitstempel in `data/cache/fetched.json`).

**Sperrungen aus Primärquellen:** Luftraumsperrungen kommen aus der TFR-Liste der FAA (`tfr.faa.gov`, Detailmeldung als XML),
Strand- und Highway-4-Sperrungen von der Stadt Starbase (`starbase.texas.gov/beach-road-access`, seit 2025 zuständig statt Cameron County).
Einordnung: TFR nach 14 CFR 91.143 (Raumfahrtbetrieb, bis unbegrenzte Höhe) = Start oder Rückkehr des Ship; welches von beiden, steht im Betriebsplan der FAA-Verkehrszentrale (`fly.faa.gov/adv/adv_spt`, Abschnitt „PLANNED LAUNCH/REENTRY“ mit Haupt- und Ausweichfenster je Flug); TFR nach 91.137(a)(1) „High Energy Testing“ mit 3,5 NM Radius = Bodentests (Static Fire, Cryo, WDR), meist über Wochen ohne einzelne Testtage.
Eine Strandsperrung, die sich mit einer 91.143-TFR überschneidet, gilt als Start, ohne solche TFR ab 3 Tagen vorher als Bodentest, davor als offen.
Eine „Road Delay“ der Stadt ist eine kurze Behinderung, in der Regel ein Transport zwischen Werk und Startplatz.
Jede neue TFR und jedes neue Sperrfenster landet in `data/log/closures.jsonl`, weil die Quellen nur aktuelle Einträge zeigen; Änderungen am Betriebsplan in `data/log/ops_plan.jsonl`.

**Erkennung geflogener Flüge:** Flüge 1 bis 14 stehen von Hand in `data/manual/flights.json` (aus der Wikipedia-Liste der Starship-Starts, Tage in UTC). Neue Flüge erkennt das Programm selbst, in dieser Reihenfolge:
1. NextSpaceflight, Ereignis „Starship Flight N“ des Stacks mit Ergebnis (Erfolg, Teilerfolg, Fehlschlag). Das Ergebnis schließt die Landung ein, steht aber oft erst viele Stunden nach dem Start fest; bis dahin führt NextSpaceflight den Flug mit Status 10, den es auch für abgebrochene Startversuche nutzt.
2. Launch Library 2, bei jedem Lauf: jeder Status nach dem Start („In Flight“, „Payload Deployed“, „Success“, „Partial Failure“, „Failure“) mit sekundengenauer Startzeit. Nur Go, TBD, Hold und TBC gelten als geplant; ein unbekannter Status zählt als gestartet, sobald die Startzeit vorbei ist. „Success“ heißt dort nur, dass der Aufstieg gelang; die Seite zeigt das Ergebnis deshalb als vorläufig, bis NextSpaceflight es bestätigt. Jede Meldung landet in `data/log/launches.jsonl`, damit ein erkannter Flug bei einem Ausfall der Quelle nicht verschwindet.
3. NextSpaceflight mit Status 10, wenn die Checkliste schon einen späteren Flug zeigt (Ergebnis offen): das Ereignis „Starship Flight N“, sonst der letzte vergangene „Launch Attempt #N“ des Stacks, der in `flights.json` für den Flug steht. NextSpaceflight benennt den Startversuch oft erst Stunden später um.

Anlass: Flug 15 startete am 13.11.2026 um 22:47 UTC, NextSpaceflight trug bis zum nächsten Tag kein Ergebnis ein, und das Programm hatte damals nur Weg 1. Die Prognose zeigte den Flug deshalb noch fast einen Tag lang als offen. Der einzige Log-Eintrag aus dieser Zeit (14.11.2026, Flug 15 am 20.11.) wurde auf Wunsch aus `data/log/forecasts.jsonl` entfernt, als Ausnahme vom Grundsatz, das Log nur anzuhängen. Prognosen nach dem Starttag zählen in der Bewertung ohnehin nicht. Schneller als der Lauf selbst ist die Erkennung nicht; GitHub startet ihn oft nur alle 4 bis 7 Stunden.
Bei Flug 16 (21.12.2026, 21:13 UTC) griff keiner der drei Wege: Die Launch Library meldete „Payload Deployed“ (Status 9), den das Programm nicht kannte, und NextSpaceflight führte den Start noch als „Launch Attempt #1“. Seit dem 22.12.2026 erkennen Weg 2 und 3 beide Fälle. Der Verlauf korrigiert sich dabei von selbst, weil er aus dem damaligen Wissen neu gerechnet wird. Den einzigen Log-Eintrag aus dieser Zeit (22.12.2026, Flug 16 am 29.12.) hat Markus wie bei Flug 15 entfernen lassen: Das Log soll einen Flug nur bis zu seinem Start führen.

**Termin von SpaceX:** Den Punkt „Confirmation from SpaceX“ hakt NextSpaceflight ab, sobald SpaceX eine Startseite mit Datum veröffentlicht (Beleglink `spacex.com/launches/starship-flight-N`).
Das Programm liest dieselben Daten direkt aus dem CMS hinter spacex.com (`content.spacex.com/api/spacex-website/launches-page-tiles/upcoming`, Feld `override` mit Fensterbeginn und -ende in Ortszeit, dazu der Begleittext der Missionsseite)
und schreibt jede Änderung in `data/log/spacex_targets.jsonl`. Seit Modell 1.13 gehen SpaceX-Termin, Startfenster im Betriebsplan und Start-TFR als offizielle Termine in die Prognose des nächsten Flugs ein (siehe unten); Strand- und Straßensperrungen nicht.
Nicht automatisch: Notices to Mariners (NGA blockiert automatische Abrufe, USCG nur als PDF) und NOTAMs außerhalb der TFR-Liste, etwa für den Wiedereintritt.

## So rechnet die Prognose

**Nächster Flug:** Aus dem Fahrzeugstand entsteht eine Glockenkurve für den Starttag: der letzte erreichte Schritt (WDR, sonst Static Fire, sonst früherer Testschritt oder Flugabstand) plus die früheren Abstände bis zum Start.
Solange ein Fahrzeug nicht fertig getestet ist, zählt auch der Flugabstand: ohne Static Fire zur Hälfte, mit einem zu 35 %. Ein wiederverwendetes Fahrzeug braucht nach seinem letzten Flug eine Wartung aus einer Kurve um 30, 45 und 60 Tage.
Fehlt nach dem Cryo-Test noch das Static Fire, kommt es aus der Kurve Cryo-Test bis Static Fire, mit zwei Regeln von Markus (seit Modell 1.14): Ist ein Fahrzeug schon länger ohne Static Fire als jeder frühere Abstand, liegt der Median in 2 Tagen (Streuung wie bisher). Fehlt nur noch der Booster, fällt sein Static Fire mit 70 % in die nächste Strandsperrung ohne Start-TFR, mit 20 % in die folgende (meist der Ausweichtermin), sonst danach. Für Ships gilt das nicht, weil ihr Static Fire in Massey ohne Strandsperrung läuft.
Ist das NET höchstens 21 Tage entfernt, wird die Kurve mit einer zweiten aus NET plus Verzug verrechnet; die schmalere zählt mehr. Beide Kurven sind log-normal über die Tage ab heute plus 1 (seit Modell 1.15, damit auch „heute“ darstellbar ist). Der Verzug kommt seit 1.15 aus zwei Kurven über den Vorlauf: dem Anteil pünktlicher Starts (logistisch, am Vortag rund zwei Drittel, bei 7 Tagen rund 30 %) und, wenn nicht pünktlich, einem log-normalen Verzug, der mit dem Vorlauf wächst. Beide sind aus den täglichen Ständen früherer Flüge geschätzt: an jedem Tag bis zum Start das NET, das die Prognose damals genutzt hätte.
Es gibt zwei Klassen von NETs. **Offizielle Termine** (SpaceX-Startseite, Startfenster im FAA-Betriebsplan, Start-TFR nach 91.143) verdrängen alle anderen und zählen 4-fach. **Alle übrigen Quellen** (Wikipedia, Wikidata, Launch Library, Medien) zählen 2-fach und erst, wenn beide Static Fires durch sind; liegt ein solches NET weniger als 10 Tage nach dem letzten Static Fire, rückt es auf diesen Abstand. Seit dem Nachtrag zu Modell 1.13 zählen sie schon, wenn nur noch ein Static Fire fehlt, dann 1-fach: Jede Simulation rückt das NET auf ihr eigenes simuliertes Static Fire plus 10 Tage.
Termine vor dem NET (offiziell, sonst dem neuesten aus jeder Quelle) werden auf den NET-Tag gesetzt, oben steht der Median der Kurve. Ist das NET heute, ist auch ein Start heute möglich, solange er nicht in den Daten steht (seit Modell 1.15); sonst liegt jeder Termin frühestens morgen. Die rote Linie in den Verlaufsgrafiken zeigt weiter jedes NET.

**Spätere Flüge:** Der letzte Test des Ships (Static Fire, sonst Cryo-Test) plus der frühere Abstand bis zum Start ergibt eine Kurve in Tagen. Ohne Test folgt das Ship dem Static-Fire-Takt seiner Baureihe, sonst dem Cryo-Takt, unabhängig von Startverzögerungen davor. Der Takt zählt ab dem letzten Ship davor, das ein Static Fire hatte oder für das eines geschätzt wird: Hatte ein Ship schon den Cryo-Test, aber noch kein Static Fire, bekommt es ein geschätztes Static Fire aus dem früheren Abstand Cryo-Test bis Static Fire.
Termine vor dem NET rücken auf diesen Tag. Jeder Flug nimmt den Startplatz, der zuerst frei ist: den zuletzt genutzten (nach einem Start mindestens 10 Tage belegt) oder einen neuen wie LC-39A, sobald er fertig ist. Wechsel der Baureihe und Lizenzwartezeiten zählen hier nicht als normale Dauer.
Wartezeiten auf die FAA-Lizenz rechnet die Prognose nicht ein, auch nicht beim nächsten Flug; für den ersten Flug von LC-39A gibt es keinen Zuschlag.

**Flüge pro Jahr:** drei Szenarien, je Simulation eines nach Gewicht gelost: Flotte 60 %, wie Falcon 9 20 %, SpaceX-Ziel 20 %. Alle beginnen mit den vier nahen Flügen aus der Prognose.
Die Flotte setzt die Prognose fort: Neue Fahrzeuge kommen im Takt der Cryo-Tests (Kurve durch die letzten Abstände der Baureihe), der mit der Fertigung um 20 % pro Jahr schneller wird, und brauchen danach Cryo-Test bis Static Fire und Static Fire bis Start aus denselben Kurven wie die nahen Flüge, jedes Jahr 15 % kürzer, höchstens auf die Hälfte. Dazu kommen Wiederverwendung (auch der Stufen der nahen Flüge), Startplätze und Pausen nach Zwischenfällen. Die Wiederverwendung beginnt am 01.02.2027; von den geborgenen Stufen fliegen dann 30 % wieder, nach einem Jahr 75 %, nach zwei Jahren 92 %, ab drei Jahren 95 % (dazwischen linear). Die erste Wartung dauert bei Ship und Booster 150 Tage. Diese Werte hat Markus festgelegt; sie sind nicht aus Daten geschätzt. Gebaut wird nur, bis je Stufe 12 Fahrzeuge in Benutzung sind (bereit, wartend oder in Wartung), ab der Gigabay in Florida 10 mehr; danach nur Ersatz für verlorene oder ausgemusterte Fahrzeuge. Die Gigabay folgt dem SpaceX-Ziel „Ende 2026“, gezählt ab Juli 2026 und verlängert mit dem Faktor 2,75 (im Mittel Oktober 2027).
Wachstum streut als Mittelwert nur schwach (Falcon 0,06, Fertigung 0,08); dafür schwankt jedes Jahr für sich (0,15), ohne dass sich ein schwaches Jahr in die folgenden fortträgt. Lange Pausen (Startplatz beschädigt) werden mit der Flugzahl seltener, bis auf 3 %, und halten in der Flotte nur den betroffenen Startplatz auf, solange ein anderer frei ist.

**Zufall:** Der Startwert der Simulationen kommt aus dem `fingerprint` der Daten, die das Modell liest: Fahrzeuge, NETs, Flüge, Annahmen, Artemis, von der Checkliste nur Flugnummer und Fahrzeuge, von der FAA nur eine offene Untersuchung, dazu Strandsperrungen und Start-TFRs aus `data/log/closures.jsonl` (seit Modell 1.14). Bei gleichen Daten bleiben die Zahlen deshalb gleich. Bis 10.12.2026 zählten die ganze Checkliste und alle FAA-Mitteilungen mit; ein Häkchen ohne Wirkung hob so den Median 2030 von 66 auf 67, der bei diesen Daten fast genau zwischen beiden liegt.

**Prognose über die Zeit:** Seit 10.12.2026 werden alle früheren Punkte der Verlaufsgraphen mit dem aktuellen Modell, dem damaligen Wissen und einem festen Startwert (`TRACK_SEED` in `src/run.py`) neu gerechnet, auch die Tage, die schon mit dem aktuellen Modellstand veröffentlicht wurden. Nur der heutige Punkt ist der veröffentlichte Stand. Vorher bekam jeder Tag einen eigenen Startwert, und die Linie wackelte ohne neue Daten um 1 bis 2 Tage (Flug 16, p90 im November: 08.02., 10.02., 08.02.). Jetzt bewegt sie sich beim nächsten Flug nur, wenn sich das damalige Wissen ändert. Bei späteren Flügen bleibt etwa ±1 Tag, weil die Wahl des Startplatzes die Zufallszahlen unterschiedlich verbraucht. Das Log selbst bleibt unverändert; die neu gerechneten Werte liegen in `data/cache/tracks.json`. Dieser Zwischenspeicher gilt nur für einen Modellstand (`model_hash`): Ändert sich das Modell, werden alle Punkte neu gerechnet, die Grafik mischt also keine Modelle.

## Selbst ändern

Im Normalbetrieb ist nichts zu tun. Wer eingreifen möchte, findet alles in `data/manual/`. Nach dem Hochladen rechnet die Seite von selbst neu.

| Datei | Inhalt |
|---|---|
| `license.json` | Einschätzung früherer Lizenz-Wartezeiten; neue Freigaben kommen automatisch aus der Checkliste |
| `artemis.json` | Artemis-Meilensteine, Faktoren und Abhängigkeiten |
| `flights.json` | Fahrzeugzuordnung und Startplatz der nächsten Flüge |
| `production.json` | Produktionsschritte mit Quelle |
| `milestones.json` | SpaceX-Ankündigungen und tatsächliche Termine |
| `assumptions.json` | Annahmen des Modells; bei Änderungen `model_version` erhöhen |

`data/log/forecasts.jsonl` ist das Prognose-Log. Einträge werden nur angehängt und nie geändert. Es enthält die nächsten Flüge (Modus, p10 bis p90): neu, sobald sich Daten, Modellstand oder Prognose ändern, sonst alle 7 Tage. Bis 10.12.2026 stand dort auch der Median der Jahre und Artemis (Median, Wahrscheinlichkeit für das Ziel).

`data/log/years.jsonl` ist das Monats-Log für alles Langfristige (seit 10.12.2026): Flüge pro Jahr und kumuliert (p10 bis p90), die Szenarien, die Flottensicht (Anteil Wiederverwendung, erster Reflug eines Ships, Startplätze, Fabriken), der aktuelle Takt, die Produktion der letzten 12 Monate und Artemis (p10, p50, p90, Wahrscheinlichkeit für das Ziel, dazu die Variante mit wenigen Tankern). Ein Eintrag beim ersten Lauf jedes Monats und bei jedem neuen Modellstand, nur angehängt. Die Seite zeigt die letzten 12 Einträge unter dem Prognose-Log.

`data/log/events.jsonl` ist das Ereignis-Log (`src/events.py`): Tests, Starts, NET-Änderungen, TFRs und Sperrungen, Checkliste, FAA-Mitteilungen und Modellstände, also alles, was die Prognose bewegen kann. Jeder Lauf hängt nur neue Einträge an. Der erste Lauf trägt rückwirkend ab dem 1.8.2026 nach, diese Einträge haben `backfill: true`. TFRs und Sperrfenster gibt es erst ab dem 11.11.2026, davor nur die Sperranordnungen der Stadt Starbase. `used: false` heißt, dass der Eintrag nicht direkt in die Prognose eingeht. Die Seite zeigt das Log eingeklappt unter „Aktueller Stand“.

**Spalte „Prognose“ im Ereignis-Log (seit 15.12.2026):** Sie zeigt die Wirkung genau dieses Eintrags auf den Median seines Flugs (ohne Flugangabe: der nächste Flug, bei einem Start: der Folgeflug). Dafür wird für jeden Eintrag am Tag des Eintrags zweimal gerechnet, mit dem heutigen Modell, dem damaligen Wissen und festem Startwert: einmal mit allen früheren Einträgen ohne ihn und einmal mit allen früheren und ihm. Spätere Einträge zählen in beiden Rechnungen nicht, auch nicht vom selben Tag. Die Reihenfolge innerhalb eines Tages ergibt die Uhrzeit, bei NETs die Erfassung im Log. Wirken zwei Einträge nur zusammen, steht die Wirkung beim späteren: So bekam am 11.12. das Static Fire von B23 die −2 Tage, weil das NET erst damit voll zählt. Dass der Vorlauf von Tag zu Tag kürzer wird, steht in keiner Zeile; die Zeilen eines Tages ergeben deshalb nicht die Tagesänderung. Gerechnet wird nur für Einträge, zu denen das Modell Daten hat (Tests, Starts, NETs, Sperrungen, FAA), nicht für die Checkliste, deren Verlauf nicht gespeichert ist. Für Modellstände steht der Unterschied zwischen dem letzten veröffentlichten Stand mit dem alten und dem ersten mit dem neuen Modell, weil sich ein altes Modell nicht nachrechnen lässt. Die Ergebnisse liegen in `data/cache/tracks.json` und werden bei einer Modelländerung ganz neu gerechnet (lokal rund 1,5 Minuten), sonst nur für neue Einträge. Bis 14.12. stand hier die Änderung über den ganzen Tag, beim ersten genutzten Eintrag des Tages. Am 15.12. stand so die −2 bei der Launch Library, obwohl sie das schon bekannte NET nur wiederholte; bewirkt hatte sie der SpaceX-Termin.
Strandsperrungen der Stadt Starbase erscheinen auf der Seite als genutzt, weil das Modell sie seit 1.14 für das Static Fire nutzt; im Log stehen die älteren Einträge noch mit `used: false`.

## Lokal starten

```
python3 src/run.py            # mit Datenabruf
python3 src/run.py --offline  # nur neu rechnen
open dist/index.html
```

## Entscheidung für Modell 1.8 (02.11.2026)

**Anlass:** Modell 1.6 sprang für Flug 15 ohne neue Daten vom 19.11. auf den 13.11. Ursachen waren feste Vergleichstöpfe beim NET-Vorlauf und eine Auslosung zwischen zwei Rechenwegen, die zwei inhaltlich nicht erklärbare Gipfel erzeugte.

**Vergleich** im Rückblick-Test (29 Zeitpunkte aus 8 Flügen), 1.7 war die lokal verbesserte Fassung von 1.6 und wurde nie veröffentlicht:

| | 1.7 | 1.8 |
|---|---|---|
| Fehler des Medians | 9,3 Tage | 8,5 Tage |
| Fehler des Gipfels | 9,4 Tage | 6,3 Tage |
| Treffer im 80 %-Bereich (Ziel: 80 %) | 90 % | 83 % |

**Verworfen:** mehr Gewicht auf das Static Fire (Test schlechter), eine links abgeschnittene Glocke ohne Häufung am NET (eine Woche vorher nur 50 % im 80 %-Bereich), ein breiterer Bereich (Gipfel deutlich schlechter).

**Einschränkung:** Die Unterschiede sind mit so wenigen Flügen nicht belegbar, und das doppelte NET-Gewicht wurde an denselben Daten gewählt. Die Wahl beruht vor allem auf der Logik; prüfen können sie erst die echten Flüge im Log.
Bekannte Schwäche: Bei viel Vorlauf kann der Bereich sehr breit werden (im Test bis rund 150 Tage nach dem Start). Ein Deckel am spätesten simulierten Stand half nicht.

## Ergänzung zu Modell 1.8 (02.11.2026, gleiche Versionsnummer)

Geändert wurden nur die Flüge nach dem nächsten und der Mindestabstand auf demselben Startplatz (10 statt 30 Tage). Der nächste Flug rechnet unverändert, der Rückblick-Test bleibt gleich. Die Versionsnummer blieb bewusst 1.8; das Log zeigt die Änderung am neuen `fingerprint` ab dem 02.11.2026.

**Grund:** Über den Flugabstand addierten sich Verzögerungen auf, obwohl Tests und Bau weiterlaufen. In 7 Testfällen ohne Baureihenwechsel fiel der Fehler bei späteren Flügen von 34 auf 13 Tage, bei gleich vielen Treffern (6 von 7) und schmaleren Bereichen. Das sind fast nur V2-Fälle, also ein schwacher Beleg.

**Verworfen:** Ein Entwurf 1.9 wollte auch den nächsten Flug umstellen. Dort war der Rückblick-Test schlechter (Gipfel-Fehler 9,0 statt 6,3 Tage, 72 % statt 83 % im 80 %-Bereich). Er liegt nur lokal auf dem Branch `modell-1.9-entwurf`.

## Zweite Ergänzung zu Modell 1.8 (02.11.2026, gleiche Versionsnummer)

Geändert wurden nur die Jahreswerte, die Flüge der nächsten Monate rechnen unverändert. Die Änderung zeigt sich im Log am `fingerprint`.

**Doppelzählung behoben:** Das Szenario „Wie Falcon 9“ wächst um 37 % pro Jahr, den Wert von Falcon 9 zwischen 2015 und 2025. Darin stecken die Pausen nach Zwischenfällen schon, deshalb zieht das Szenario sie nicht noch einmal ab. Es ist damit in beiden Ansichten (mit und ohne schwere Zwischenfälle) gleich. Es ergibt für 2032 nun rund 34 statt 24 Flüge, Falcon 9 hatte an der vergleichbaren Stelle (2020 und 2021) 25 und 31, also liegt es jetzt etwas darüber.

**Gewichte:** Falcon 20 % statt 35 %, Flotte 43 % statt 35 %, SpaceX-Ziel 37 % statt 30 %. Der Rest wurde im alten Verhältnis verteilt. Das Szenario passt für die nächsten Jahre gut, danach ist es eher der Fall „die Technik bremst länger als gedacht“: Falcon 9 hing lange an externen Kunden, Starship hat mit Starlink und Artemis eigenen Bedarf. Die 20 % sind eine Einschätzung ohne Daten, wie zuvor die 35 %.

## Modell 1.10 (16.11.2026)

Auf Wunsch von Markus entfernt, als Ausnahme von „bis Flug 16 keine Modelländerungen“. Anders als bei den Ergänzungen zu 1.8 ändern sich der nächste Flug und der Rückblick-Test, deshalb eine neue Versionsnummer. Sie heißt 1.10 und nicht 1.9, weil 1.9 der verworfene Entwurf auf dem Branch `modell-1.9-entwurf` ist.

**Keine Lizenz-Wartezeit mehr:** Der nächste Flug bekam bisher mit 5 % (neues Flugprofil 25 %) einen Zuschlag von im Median 7 (14) Tagen, solange die Checkliste keine Freigabe zeigte. Die Lizenz kam bei fast allen Flügen rechtzeitig, das Warten hat keine Relevanz.

**Kein Zuschlag für LC-39A:** Ist Flug 16 der nächste Flug, kamen mit 60 % im Median 30 Tage für den neuen Startplatz dazu, ohne Beleg. Der Startplatz sieht derzeit rechtzeitig fertig aus. Die 60 % für LC-39A statt Pad 2 bleiben; sie wirken beim nächsten Flug nicht mehr.

**Wirkung** (Stand 16.11.2026, gleiche Daten): Flug 16 Median vom 31.01.2027 auf den 10.01.2027, 80 %-Bereich 22.12.2026 bis 10.02.2027 statt 01.01. bis 22.03.2027. Die späteren Flüge rücken um wenige Tage nach vorn. Rückblick-Test: Fehler des Medians über alles 8,1 statt 8,8 Tage, 84 % im 80 %-Bereich wie zuvor.

**Pausen nach Zwischenfällen neu (gleicher Änderungsdurchgang, noch 1.10):** Die Jahreswerte zogen bisher eine Pause aus der Liste 147, 26, 17, 178, 135 und 16 Tage. Die Liste war nicht begründet, 147 und 26 ließen sich keinem Ereignis zuordnen. Bei Flug 15 ergab das im Median 79 Tage Pause und im Mittel 16 Tage Verzug pro Flug. Falcon 9 stand seit 2024 nach Zwischenfällen nur 3 bis 15 Tage (Starlink 9-3, Starlink 8-6, Crew-9, Starlink 12-20, Starlink 17-32), Starship nach den Fehlschlägen von Flug 7 bis 9 grob 0 bis 40 Tage über dem normalen Abstand. Monate dauerte es nur 2015 und 2016 (CRS-7 177 Tage, AMOS-6 135 Tage) und nach Flug 1. Die Pause wird jetzt nach Schwere gelost (`stand_down` in `assumptions.json`, mit Belegen): 15 % 90 bis 180 Tage (Startplatz zerstört oder Umbau nötig), 55 % 7 bis 45 Tage (Fahrzeug verloren), 30 % 3 bis 10 Tage (Panne ohne Verlust), wie bisher mit steigender Flugzahl etwas kürzer. Das Risiko pro Flug bleibt bei der Starship-Bilanz (20 % bei Flug 14, Rückgang hoch −0,6), weil Starship deutlich schwieriger ist als Falcon 9.
Die Trennung „mit“ und „ohne schwere Zwischenfälle“ entfällt, es gibt nur noch eine Jahresprognose mit Pausen. Das Prognose-Log enthält deshalb ab dem 16.11.2026 kein Feld `years_no_incident` mehr.
**Wirkung** (Stand 16.11.2026): Flüge bis Ende 2030 im Median 112 statt 93, bis Ende 2032 292 statt 225 (ohne Zwischenfälle waren es 337). 2030 48 statt 35 Flüge, 2032 94 statt 70. Die nahen Flüge und der Rückblick-Test ändern sich nicht.
**Später prüfen:** ob das Risiko pro Flug schneller sinkt, wie bei Falcon 9 (im Test mit −1,0 statt −0,6 bis 2032 rund 15 % mehr Flüge), und ob mehrere Startplätze eine Pause verkürzen, wenn nur einer beschädigt ist.

## Modell 1.11 (25.11.2026)

Auf Wunsch von Markus, wieder als Ausnahme von „bis Flug 16 keine Modelländerungen“.

**Static-Fire-Takt ab geschätzten Static Fires:** Ein späterer Flug, dessen Ship noch keinen Test hatte, folgte dem Static-Fire-Takt ab dem letzten echten Static Fire der Baureihe. Für S45 (Flug 18) hieß das: S42 am 27.10.2026 plus drei Abstände von 51 oder 67 Tagen. Dabei hatten S43 und S44 ihre Cryo-Tests schon (23.10. und 20.11.2026), waren also weiter, als der Takt annahm. Jetzt bekommt jedes Ship dazwischen, das den Cryo-Test schon hatte, aber noch kein Static Fire, ein geschätztes Static Fire: Cryo-Test plus früherer Abstand Cryo-Test bis Static Fire (V2 und V3 ohne die ersten Ships einer Baureihe, zuletzt 44 bis 63 Tage). Der Takt beginnt beim letzten dieser Ships, für S45 also bei S44 mit einem Abstand statt drei. Die Reihenfolge der Ships bleibt erhalten.

**Wirkung** (Stand 25.11.2026, gleiche Daten): Flug 18 Median vom 14.05. auf den 04.04.2027, 80 %-Bereich 14.03. bis 29.04. statt 17.04. bis 12.06.2027. Flug 19 vom 13.07. auf den 03.06.2027. Flug 16 und 17 und die Jahreswerte ändern sich nicht, der Rückblick-Test auch nicht, weil er nur den nächsten Flug prüft.

**Zur Wiedervorlage** gehört das zu Punkt 5 unten: Hält der Takt, wenn er an einem geschätzten statt an einem echten Static Fire hängt?

## Modell 1.12 (06.12.2026)

Auf Wunsch von Markus, wieder als Ausnahme von „bis Flug 16 keine Modelländerungen“. Eine erste Fassung von 1.12 (nur der Startplatz) lief am 06.12.2026 kurz und steht mit dieser Nummer im Log; ab dem Eintrag mit `model_hash` gilt die Fassung unten.

**Nächster freier Startplatz:** Flüge nach dem nächsten hatten einen festen Startplatz. Flug 16 wartete so mit 60 % auf LC-39A (Plan 31.12.2026, verlängert um den Faktor 1,45, also etwa Ende Januar). Sobald er der nächste Flug war, entfiel das, weil der nächste Flug den Startplatz als frei annimmt. Das erzeugte am 13.11.2026 einen Sprung ohne neue Information. Jetzt nimmt jeder spätere Flug den Startplatz, der zuerst frei ist: den zuletzt genutzten oder einen der zugeordneten neuen, sobald er fertig ist. Die Zuordnung in `flights.json` (60 % LC-39A) wirkt nicht mehr auf den Termin. Ob SpaceX tatsächlich so vorgeht, ist eine Annahme.

**Sonderfälle ausgeschlossen:**
- Der erste Flug jeder Baureihe (Flug 1, 7, 12) zählt jetzt auch bei Cryo-Test bis Static Fire und beim letzten Static Fire bis Start des nächsten Flugs nicht mehr. Bei Flug 12 war B19 der erste V3-Booster; das erste Static Fire auf Pad 2 brach am 16.03.2026 wegen der Bodenanlage ab, das letzte volle kam erst am 07.05. (93 Tage nach dem Cryo-Test).
- B16 (Flug 10, 97 Tage Cryo-Test bis Static Fire) wartete in der Reihe, weil Flug 9 mit dem wiederverwendeten B14 flog. Schlussfolgerung aus der Reihenfolge, keine Quelle, die das bestätigt.
- Flugabstände nach den Fehlschlägen von Flug 8 und 9 (82 und 91 Tage, Unfalluntersuchung, bei Flug 10 zusätzlich Verlust von S36) zählen nicht mehr als normaler Abstand (`gap_excluded` in `flights.json`). Das wirkt auch auf die Trend-Grafik und den einfachen Abstand im Rückblick-Test.

**Kurven statt Einzelwerte:** Die Dauern (Cryo-Test bis Static Fire, Static Fire bis Start, Cryo-Test bis Start, Generalprobe bis Start, Flugabstand, Test-Takt der Baureihe) werden nicht mehr als einzelne frühere Werte gezogen, sondern aus einer log-normalen Kurve durch diese Werte, jüngere stärker gewichtet. Die Breite enthält den bisherigen Streuzuschlag (18 %, beim Flugabstand 20 %, beim Takt 15 %), weil wenige Werte die Streuung unterschätzen. Ist seit einem Test schon Zeit vergangen, zieht die Kurve nur noch längere Dauern. Bisher galt jede schon verstrichene Dauer als „sofort“. Die Kurven passen sich bei jedem Lauf an neue Daten an. NET-Verzug und die angenommenen Abstände für wiederverwendete Fahrzeuge bleiben Einzelwerte.

**Wirkung** (gleiche Daten, Median und 80 %-Bereich):
- 06.12.2026, Flug 16: 04.01.2027 (23.12.2026 bis 23.01.2027) statt 05.01. (19.12.2026 bis 10.02.2027). Flug 17 06.02., Flug 18 27.03., Flug 19 19.05.2027.
- 12.11.2026, Flug 16: 11.01.2027 statt 25.01.2027; der Sprung am 13.11. ist weg.
- Rückblick-Test über alles: Fehler des Medians 8,2 statt 8,1 Tage, Verzerrung −0,2 statt +1,9 Tage, im 80 %-Bereich 78 % statt 84 %, im 50 %-Bereich 50 % wie zuvor. Die Bereiche sind schmaler und treffen etwas seltener.

**Verlaufsgraphen:** Jeder Log-Eintrag trägt jetzt `model_hash` (Code, Annahmen, ausgeschlossene Abstände). Stände eines anderen Modellstands werden für die Grafiken mit dem aktuellen Modell und dem damaligen Wissen neu gerechnet, damit Modelländerungen keine Knicke erzeugen. Die neu gerechneten Werte liegen in `data/cache/tracks.json` und werden nur bei einer Modelländerung neu erzeugt. Ab dem Beginn des Logs (31.10.2026) erscheinen sie wie bisher durchgezogen mit Punkt, im Hover mit dem Hinweis „mit dem heutigen Modell neu gerechnet“; gestrichelt ist nur die Zeit davor. Das Prognose-Log selbst bleibt unverändert.

## Modell 1.15 (12.12.2026)

Von Markus gewünscht, nur für den nächsten Flug. Anlass: In der Verlaufsgrafik von Flug 15 (Start 13.11.2026) stand der Median am 11.11. auf dem 14.11. und sprang am 12.11. auf den 15.11. Am Morgen des Starttags lag keine einzige Simulation auf dem 13.11. Dazu Markus' Vorgabe: Verteilungskurven statt Ziehen aus Töpfen.

**Start heute möglich:** Bisher lag jeder simulierte Termin mindestens einen Tag nach dem Rechentag. Am Starttag schloss das Modell den Start also aus, bevor er in den Daten stand. Jetzt ist der heutige Tag möglich, wenn das NET heute ist. Damit „heute“ auf der log-Skala darstellbar ist, rechnet die Kurve des nächsten Flugs in Tagen ab heute plus 1 (heute = 1). Bei mehr Vorlauf ändert das fast nichts.

**Verzug als Kurve statt Topf:** Bisher kam der Verzug gegenüber dem NET aus einem Topf früherer Fälle mit ähnlichem Vorlauf (±3 Tage, mindestens 10 Fälle). Der Topf zählte NET-Änderungen, nicht Tage: Ein NET, das zehn Tage hielt, zählte nur mit seinem Vorlauf bei der Meldung. Am Vortag des NET mischte er Fälle mit 0 bis 4 Tagen Vorlauf und kam für Flug 15 auf 39 % pünktlich. Gezählt an den täglichen Ständen waren es am Vortag 67 % (12 von 18), die übrigen 1 bis 3 Tage später. Jetzt sind es zwei Kurven über log(1 + Vorlauf), geschätzt aus allen täglichen Ständen bis 30 Tage vor dem Start, jüngere Flüge stärker gewichtet: Anteil pünktlich logistisch, Verzug wenn nicht pünktlich log-normal mit wachsendem Median. Stand vor Flug 16: pünktlich am Starttag 81 %, am Vortag 67 %, bei 3 Tagen 49 %, bei 7 Tagen 31 %, bei 14 Tagen 18 %; Verzug wenn nicht pünktlich im Median 2 Tage am Vortag, 3 Tage bei 7 Tagen. NETs vor beiden Static Fires zählen nicht, so fallen veraltete Termine heraus. `net_window_days` und `net_window_min_values` sind entfallen.

**Getestet und verworfen:**
- Beide Kurven ab dem Tag vor dem NET rechnen (NET = 1): Die Kurve aus dem Fahrzeugstand wird dann gekappt und erscheint sehr schmal; bei Flug 14 fiel der 80 %-Bereich 10 Tage vorher auf einen Tag zusammen.
- Gewicht der NET-Kurve nach ihrer Breite in Tagen statt auf der log-Skala, und ein Streuzuschlag von 1,25 kurz vor dem Start. Beides wurde an einzelnen Fällen und an einem Rückblick-Test mit 9 Flügen je Vorlauf ausgerichtet und hätte das Modell bis 21 Tage vor dem NET verändert. Markus wollte eine Änderung nur kurz vor dem Start und kein Anpassen an wenige Punkte. Ohne diese beiden Teile ist der Sprung bei Flug 15 trotzdem weg; er lag an den falschen 39 % am Vortag.

**Wirkung** (gleiche Daten, fester Seed, 1.14 gegen 1.15):
- Flug 15: Median am 11.11. 14.11. wie bisher, am 12.11. 13.11. statt 15.11., am Starttag vor dem Start 13.11. statt 14.11.
- Flüge 13 bis 15, je die letzten 11 Tage vor dem Start (Start noch nicht in den Daten): Fehler des Medians im Mittel 1,8 statt 2,2 Tage, Start im 80 %-Bereich 30 von 33 statt 26 von 33 Ständen.
- 7 Tage vor dem Start: Median bei allen 9 Flügen wie bisher, Bereiche um höchstens einen Tag verschoben. Im 50 %-Bereich 3 statt 4 von 9 (Flug 11 liegt einen Tag vor dem Bereich statt auf dessen Rand).
- Rückblick-Test über alles: Fehler des Medians 7,8 Tage wie bisher, Verzerrung −0,2 statt −0,3 Tage, im 50 %-Bereich 44 % wie bisher, im 80 %-Bereich 78 % statt 72 %. Mit 9 Flügen je Vorlauf sind Unterschiede von einem Flug (11 Punkte) Rauschen.
- Flug 16, Stand 11.12. nach dem Static Fire von B23 (Wikipedia-NET 20.12., in der Rechnung 21.12.): Median 25.12. wie mit 1.14, 80 % 21.12. bis 31.12. statt bis 01.01. Vor dem Static Fire lagen beide beim Median 27.12.; das Static Fire lag in der Sperrung, für die schon 70 % angesetzt waren, der Median rückt um 2 Tage, der 80 %-Bereich wird gut 3 Tage schmaler.
- Flüge 17 bis 19 und die Jahreswerte ändern sich nur im Rauschen.
- Im Annahmen-Text heißt es jetzt „Median“ statt „Mitte“ (Umbenennung vom 12.12.2026).

## Modell 1.14 (10.12.2026)

Von Markus gewünscht, nur für den nächsten Flug. Anlass: B23 lag am 10.12. 56 Tage nach dem Cryo-Test ohne Static Fire, länger als jeder frühere Abstand bei V3-Boostern (34 bis 46 Tage). Die Kurve sagte deshalb jeden Tag „Static Fire in etwa 5 Tagen“; Flug 16 rutschte täglich um einen Tag (31.12. am 09.12., 01.01. am 10.12.) und wäre am Tag des Static Fire um etwa 6 Tage nach vorn gesprungen, ein Sägezahn.

**Überfälliges Static Fire:** Ist ein Fahrzeug des nächsten Flugs länger ohne Static Fire als jeder frühere Abstand Cryo-Test bis Static Fire, wird die Kurve so verschoben, dass der Median in 2 Tagen liegt; die Streuung bleibt. Die Prognose steigt weiter, solange nichts passiert (Rampe), springt beim Static Fire aber höchstens um rund 2 Tage zurück.

**Strandsperrung:** Hat das Ship sein Static Fire und fehlt nur noch der Booster, legt jede Simulation das Static Fire mit 70 % in die nächste bekannte Strandsperrung ohne Start-TFR, mit 20 % in die folgende, sonst nach den Sperrungen wie ohne. Booster machen ihr Static Fire auf Pad 2, dafür sperrt Starbase Strand und Highway 4 (B19 bis B21 jeweils mit Sperrverfügung am selben oder nächsten Tag). Ships testen in Massey; beim Static Fire von S43 am 05.12. gab es keine Strandsperrung, deshalb gilt die Regel nicht für sie. Die nächtlichen Straßenbehinderungen (Transporte) und „Engines Installed“ in der Checkliste taugen nicht als Signal: Transporte gab es seit dem 11.11. elf, ohne Angabe des Fahrzeugs, und die Checkliste meldete „Engines Installed“ bei S43 erst nach dem Static Fire. Die 70 % und 20 % sind von Markus festgelegt; das Sperrungs-Log beginnt am 11.11.2026 und enthält noch kein Static Fire eines Boosters.

**Startplatz Flug 16:** In `flights.json` stand LC-39A (60 %). Flug 16 startet von Starbase, jetzt Pad 2. Wirkung bei gleichem Seed: spätere Flüge 0 bis 1 Tag später, 2032 108 statt 109 Flüge.

**Wirkung** (Stand 10.12.2026, Strandsperrung 10.12. mit Ausweichtermin 11.12. bekannt): Flug 16 Median 25.12. statt 01.01. (80 %: 20.12. bis 02.01.). Durchgerechnet für den 05. bis 16.12. mit festem Seed: Mit einem Static Fire am 10. oder 11.12. bleibt Flug 16 danach zwischen 23. und 26.12., ohne Rücksprung. Ohne Static Fire steigt der Median vom 25.12. (Sperrung bekannt) auf den 01.01. am 16.12. Der verbleibende Sprung kommt, wenn eine Sperrung bekannt wird (am 09.12. vom 29. auf den 25.12.): Sie macht das Static Fire genauer und schneidet die späten Fälle ab. Flüge 17 bis 19 ändern sich um höchstens einen Tag. Die Jahreswerte ändern sich nur im Rauschen und weil Flug 16 öfter noch 2026 startet (2026: 5 statt 4, 2030: 67 statt 66).

## Modell 1.13 (09.12.2026), Nachtrag

**NET schon vor dem letzten Static Fire:** Im ersten Stand von 1.13 zählte ein NET aus den übrigen Quellen erst nach beiden Static Fires. Am Tag des Static Fire sprang die Prognose dadurch um rund eine Woche nach vorn (Flug 16: 05.01. ohne NET, 29.12. nach einem Static Fire am 14.12., dem erwarteten Tag). Jetzt zählt das NET schon, wenn mindestens ein Fahrzeug sein Static Fire hat, mit Gewicht 1. Jede Simulation rückt es auf ihr eigenes Static Fire plus 10 Tage; das echte Static Fire ersetzt dann nur das simulierte.

- Flug 16, Stand 09.12.: Median 31.12. (80 %: 23.12. bis 12.01.) statt 05.01.
- Mit Static Fire am 10.12., 14.12. oder 18.12. unverändert 25.12., 29.12. und 02.01.
- Rückblick-Test: Fehler 7,9 statt 7,7 Tage, im 80 %-Bereich 72 % statt 75 %. Nur zwei frühere Fälle hatten ein NET zwischen erstem und zweitem Static Fire (Flug 10 und 12); Flug 12 wird etwas schlechter. Das ist kein Beleg für oder gegen die Regel; entschieden wurde wegen der Sprünge. Ohne die Bedingung „ein Static Fire durch“ wurde Flug 8 deutlich schlechter.
- `net_before_sf` und `net_pending_weight` in `assumptions.json` schalten die Regel ab oder gewichten sie anders.

**Wiederverwendung, von Markus festgelegt:** Ship 42 wurde bei Flug 15 gefangen; Markus geht davon aus, dass ab jetzt bei fast jedem Flug ein Fang versucht wird, nicht jeder gelingt und die ersten Starts aus Florida offen sind. Bisher galt: Beginn nach SpaceX-Plan „Ende Januar 2027“, mit dem Faktor 2,75 verlängert (im Mittel Ende Juli 2027), Anteil 80 % × (1 − e^(−Jahre/1,2)), also 45 % nach einem Jahr, erste Wartung eines Ships 240 Tage. Jetzt: Beginn 01.02.2027 ohne Verzugsfaktor, Anteil über Stützstellen 30 % / 75 % / 92 % / 95 % zum Start und nach 1, 2 und 3 Jahren, erste Wartung eines Ships 150 Tage (wie beim Booster). Für Booster gilt dasselbe.
Zum Vergleich: Bei Falcon 9 flogen im ersten Jahr der Wiederverwendung (2017) 5 von 18 Starts mit gebrauchtem Booster, 2018 gut die Hälfte, erst ab 2020 die große Mehrheit. B14 flog 2025 nach 131 Tagen wieder. Die Festlegung ist also schneller als Falcon 9. Mit einem Falcon-ähnlichen Anteil (30 / 50 / 70 / 90 % nach 0, 1, 2, 4 Jahren) käme das Szenario Flotte 2028 auf 18 statt 23 Flüge (bei 120 Tagen erster Wartung gerechnet), mit 240 Tagen erster Wartung auf 20. Gewählt: 150 Tage, wie beim Booster.

**Fertigung und Wiederverwendung gekoppelt (von Markus festgelegt):** Jede Annahme für sich ist vertretbar, zusammen eher nicht: Die Fertigung wuchs um 25 % pro Jahr, und die Wiederverwendung kam obendrauf. Bei Falcon 9 sank die Fertigung neuer Booster mit der Wiederverwendung von rund 13 (2017) auf 3 bis 5 pro Jahr, weil keine mehr gebraucht wurden; gewachsen ist nur die Fertigung der Oberstufen. Starship hat keine Wegwerfstufe, auf die die Fabrik ausweichen kann. Deshalb jetzt: Fertigung +20 % pro Jahr und eine Obergrenze für Fahrzeuge in Benutzung je Stufe, Starbase 12 (2 Megabays mit je 3 Plätzen und die Gigabay mit 24 Plätzen reichen theoretisch für je 15 Ships und Booster in verschiedenen Baustadien, ausgelastet sind die Hallen nie ganz), die Gigabay in Florida 10 weitere. Ist die Grenze erreicht, wird nur Ersatz gebaut.
Die Obergrenze bremst erst ab 2030 (Flotte 2030 69 statt 72, 2031 97 statt 107, 2032 115 statt 123), weil Florida im Mittel ab Oktober 2027 zählt. Gezählt ab der Ankündigung im März 2025 läge Florida um 2030.
- Flüge pro Jahr (10 % / Median / 90 %): 2027 6 / 9 / 15, 2028 9 / 21 / 45, 2029 12 / 45 / 72, 2030 16 / 66 / 105, 2031 22 / 90 / 127, 2032 30 / 107 / 137 (vor dem Nachtrag 6 / 8 / 16, 7 / 12 / 45, – / 23 / –, 16 / 42 / 91, – / – / –, 30 / 93 / 136).
- Zwischenfälle kosten im Szenario Flotte wenig (gerechnet mit 120 Tagen erster Wartung, ohne Obergrenze): ohne sie 2028 24 statt 23, doppelt so häufig 22. Gründe: Die Wahrscheinlichkeit pro Flug sinkt auf rund 10 %, die Pausen dauern meist zwei bis vier Wochen, Zwischenfälle hängen nicht zusammen, und die Fertigung läuft weiter, sodass wartende Fahrzeuge danach schnell nacheinander starten. Selbst wenn jedes Fahrzeug nach einer Pause genauso lange nachgearbeitet werden muss, sind es 22.

## Modell 1.13 (09.12.2026)

Auf Wunsch von Markus, wieder als Ausnahme von „bis Flug 16 keine Modelländerungen“.

**NET in zwei Klassen:** Für Flug 16 stand seit dem 05.12. ein NET 16.12. aus einer Präsentation in Wikipedia, obwohl B23 noch kein Static Fire hatte. Offizielle Termine (SpaceX, FAA-Betriebsplan, Start-TFR) kommen erst kurz vor dem Start und verdrängen jetzt alle anderen, mit Gewicht 4. NETs aus den übrigen Quellen zählen erst nach beiden Static Fires, mit Gewicht 2.
Seit Flug 6 lagen zwischen dem letzten Static Fire und dem Start nie weniger als 14 Tage; alle 14 NETs, die knapper lagen, wurden verschoben. Ganz verwerfen ließen sie sich aber nicht: Im Rückblick-Test wurde die Prognose damit schlechter (Grenze 14 Tage: Fehler 8,6 statt 8,2 Tage, im 80 %-Bereich 62 % statt 78 %; Grenze 10: 8,4 und 66 %; „bisheriges Minimum minus 3“: 8,8 und 66 %). Ein zu frühes NET zeigt trotzdem, dass SpaceX bald starten will (Flug 13: NET 6 Tage nach dem Static Fire, 8 Tage verschoben, die Prognose damit aber fast genau). Deshalb rückt ein solches NET auf letztes Static Fire plus Grenze, statt verworfen zu werden. Getestet: Grenze 10 Tage 8,0 Tage und 75 %, 12 Tage 8,0 und 72 %, 14 Tage 8,0 und 72 %, „Minimum minus 3“ 8,2 und 69 %. Gewählt: 10 Tage. `net_early_mode` in `assumptions.json` stellt auf Verwerfen um.

**Kurven statt Einzelwerte:** Auch der Verzug gegenüber dem NET (Wahrscheinlichkeit für „pünktlich“ plus Kurve) und die Wartung wiederverwendeter Fahrzeuge (Kurve um 30, 45, 60 Tage, verstrichene Zeit zählt nicht mehr) ziehen nicht mehr einzelne Werte.

**Flugabstand nach Fortschritt:** Ohne Static Fire zählt er weiter zur Hälfte, mit einem Static Fire zu 35 % (getestet 50, 35, 25 und 0 %; 35 % und 25 % gleich gut, 35 % traf den 50 %-Bereich öfter).

**Jahreswerte:** Fertigungstakt als Kurve über die Abstände der Cryo-Tests (heute 7,9 Ships pro Jahr statt 6,8 aus dem 9-Monats-Fenster), Flotte als Fortsetzung der nahen Prognose mit Testdauern (siehe oben), Gewichte Flotte 60 % (statt 43), Falcon 20 % (gleich), SpaceX-Ziel 20 % (statt 37). Das untere Ende 2032 lag bei 19 Flügen, weil Falcon-Wachstum und Fertigungswachstum je einmal für alle Jahre gelost wurden (Streuung 0,15 und 0,2): In 10 % der Läufe wuchs Starship sechs Jahre lang kaum. Jetzt streut das mittlere Wachstum schwach, jedes Jahr schwankt für sich. Lange Pausen werden mit der Flugzahl seltener und treffen in der Flotte nur einen Startplatz.

**Wirkung** (Stand 09.12.2026, gleiche Daten):
- Flug 16 bis 19: Median unverändert (05.01., 06.02., 27.03., 19.05.2027), Bereiche fast gleich.
- Flüge pro Jahr (10 % / Median / 90 %): 2027 6 / 8 / 16 statt 6 / 9 / 19, 2028 7 / 12 / 45 statt 5 / 13 / 50, 2030 16 / 42 / 91 statt 13 / 50 / 101, 2032 30 / 93 / 136 statt 22 / 94 / 142. Bis Ende 2032 insgesamt im Mittel 264 statt 299.
- Rückblick-Test über alles: Fehler des Medians 7,7 statt 8,2 Tage, Verzerrung −0,2 wie zuvor, im 80 %-Bereich 75 % statt 78 %, im 50 %-Bereich 44 % statt 50 %.
- Szenario B23 mit Static Fire am 10.12., Stand 11.12., NET weiter 16.12.: Median 25.12. (bisher 23.12.); das NET rückt auf den 20.12.

**Ansicht:** Die Seite hatte kein Viewport-Tag, Handys zeigten sie deshalb verkleinert in rund 980 px Breite. Jetzt mit Viewport-Tag; auf dem Handy Flugkarten und Verlaufsgrafiken zu zweit, Flüge pro Jahr untereinander, Szenarien mit kurzen Namen. Der Vergleich mit Falcon 9 zeigt Flüge pro Jahr über den Jahren ab dem ersten Flug. „Offizielles NET“ heißt auf der Seite jetzt nur „NET“, weil „offiziell“ für SpaceX, FAA und TFR steht.

## Zur Wiedervorlage

**Nach den nächsten zwei Starts (Flug 15 und 16, voraussichtlich Februar oder März 2027) prüfen:**

1. **NET-Faktoren 8-fach und 30-fach:** Sie sind nicht aktiv. Prüfen, ob sie den nächsten Flug kurz vor dem Start verbessern (ab 7 und ab 3 Tagen vor dem NET, Code im Entwurf 1.9). Vergleichswerte der Historie: am Tag vor dem NET rund 32 % genau auf dem NET-Tag, 60 % bis 2 Tage danach; Modell 1.8 rechnet für den 11.11.2026 bei unveränderten Daten nur mit 13 bis 14 % und rund 41 %.
2. **Entwurf 1.9 insgesamt:** Hat sich beim nächsten Flug die Rechnung in Tagen mit bereinigten Vergleichswerten bewährt? Sie war im Test 30 Tage vorher mit 38 % im 80 %-Bereich zu schmal.
3. **Hauptzahl:** Lag der Median oder der wahrscheinlichste Tag näher am echten Start? Die Tabelle „Bewertung der echten Prognosen“ zeigt beide Fehler.
4. **Scrubs:** Sie sind bewusst nicht im Modell, weil sie vermutlich seltener werden. Gibt es bei Flug 15 oder 16 noch Scrubs, kommen eine Wahrscheinlichkeit für einen Scrub und eine für eine Reparaturpause dazu.
5. **Spätere Flüge:** Traf der Takt? Der Static-Fire-Takt für V3 beruht bisher auf nur zwei Abständen (51 und 67 Tage). Prüfen, ob das Ship als Taktgeber stimmt und ob die schmaleren Bereiche halten.
6. **Startplatz-Abstand von 10 Tagen:** Er ist eine Einschätzung ohne Daten. Bisher gibt es nur Flugabstände je Pad (Pad 1 mindestens 37 Tage, Pad 2 bisher 63 und 66), keine Dauer der Pad-Arbeiten. Er gilt auch im Flottenmodell.
7. **LC-39A:** Der Plan vom 31.12.2026 und der Faktor 1,45 sind Annahmen. Der Zuschlag von im Median 30 Tagen beim nächsten Flug ist seit dem 16.11.2026 entfernt. Flug 16 startet von Starbase (korrigiert am 10.12.2026); prüfen, wann LC-39A wirklich fertig ist.
8. **Lizenz:** Seit dem 16.11.2026 rechnen alle Flüge ohne Wartezeit. Prüfen, ob eine fehlende Lizenz einen Start doch verzögert hat.
9. **Quellen:** TFRs, FAA-Betriebsplan, SpaceX-Termin und Strand- und Straßensperrungen kommen seit dem 11.11.2026 direkt aus Primärquellen (siehe oben); Notices to Mariners nur aus der NextSpaceflight-Checkliste, das NET aus Wikipedia und Launch Library. Die Prognose nutzt seit Modell 1.14 Strandsperrungen für das Static Fire eines Boosters (siehe Punkt 14), sonst noch nicht. Mit `data/log/closures.jsonl` prüfen, wie zuverlässig eine Start-TFR den Starttag anzeigt, und dann entscheiden, ob sie in die Prognose eingeht.
10. **Trend bei den nahen Flügen** (vereinbart am 06.12.2026): Die Jahreswerte enthalten Wachstum, die nahen Flüge nur die stärkere Gewichtung jüngerer Flüge. Prüfen, ob die Kurven für Testdauern und Flugabstand einen geschätzten Trend bekommen (Abstände schrumpfen pro Flug um einen Faktor aus den Daten). Bei V3 gibt es dafür erst wenige Flüge. Dazu gehört eine durchgehende Kette Cryo-Takt, Cryo-Test bis Static Fire, Static Fire bis Start für spätere Flüge, damit der Wechsel der Rechenweise beim ersten Test eines Ships keinen zusätzlichen Sprung erzeugt.
11. **Kurven und Bereiche (1.12):** Mit den Kurven liegen im Rückblick-Test 78 % statt 84 % der Starts im 80 %-Bereich, mit 1.13 75 %. Prüfen, ob der Streuzuschlag reicht.
12. **NET-Klassen (1.13):** Das Gewicht 4 für offizielle Termine ist eine Annahme ohne Vergleichsdaten (bisher nur Flug 15, pünktlich). Mit den Flügen 16 und 17 prüfen, wie genau SpaceX-Seite, Betriebsplan und Start-TFR waren. Ebenso, ob 10 Tage nach dem Static Fire als Grenze für die übrigen NETs passen. Und ob NETs vor dem letzten Static Fire (Nachtrag zu 1.13) die Prognose verbessern.
13. **Flotte (1.13):** Testdauern 15 % kürzer pro Jahr, Streuung der Jahre 0,15 und Rückgang der langen Pausen bis 3 % sind Annahmen. Prüfen, ob der Fertigungstakt (heute 7,9 Ships pro Jahr) hält und ob die Abstände Cryo-Test bis Static Fire wirklich kürzer werden. Die Wiederverwendung (von Markus festgelegt) mit dem ersten Reflug eines Ships vergleichen: Wann war er, nach wie vielen Tagen, und wie viele gefangene Ships flogen wieder? Ebenso, ob Zwischenfälle in Serie kommen (wie Flug 7 bis 9 im Jahr 2025); das Modell lost sie unabhängig.
14. **Static Fire beim nächsten Flug (1.14):** Prüfen, ob die Static Fires der Booster in die angekündigten Strandsperrungen fielen (Hauptfenster, Ausweichtermin, später) und ob 70 % und 20 % passen. Ebenso, ob überfällige Fahrzeuge ihr Static Fire im Mittel wirklich nach etwa 2 Tagen hatten. Und ob die Ships ihr Static Fire weiter ohne Strandsperrung machen.
15. **NET kurz vor dem Start (1.15):** Nach Flug 16 und 17 prüfen, ob der Median in den letzten Tagen vor dem Start ruhig bleibt und am Starttag den richtigen Tag trifft, und ob die Kurven für den Verzug (pünktlich am Vortag rund zwei Drittel) zu den neuen Starts passen. Nach dem Prinzip bewerten, nicht nach einzelnen Prozentpunkten im Rückblick-Test.

**Nach dem nächsten Start (Flug 16) außerdem prüfen** (vereinbart am 15.11.2026): Gibt es eine neue Tendenz beim Abstand vom letzten Static Fire bis zum Flug, und sollte die Vorhersage deshalb korrigiert werden? Wird die Zeit zwischen Cryo-Test und Flug wirklich kürzer? Bis dahin keine weiteren Änderungen am Modell.

**Nach Flug 17: EINE Rechnung für alles** (Wunsch von Markus, 22.12.2026). Heute gibt es getrennte Rechenwege für den nächsten Flug, für spätere Flüge und für die Jahreswerte (Flotte). Künftig soll es eine einzige Rechnung geben: Sie berechnet den nächsten Flug genauso wie alle weiteren, und aus ihr ergeben sich auch die Jahresprognosen. Wie diese Rechnung genau aussieht, wird nach Flug 17 mit mehr Daten entschieden. Anlass: Nach Flug 15 und 16 fielen alle Prognosen in Stufen, vor allem bei den Cryo-Tests neuer Ships (S44, S45), weil die Ships schneller kamen, als die Kurven erwarteten. Ein Entwurf 1.16 mit verschiedenen Gewichtungen und einer Lernkurve nach Falcon 9 wurde getestet und verworfen.

**Nach Flug 17 die Prognose prüfen und eventuell feinjustieren** (Stand der Vereinbarung: 31.10.2026, Modell 1.2).
Zu prüfen: Trefferquote im Log, Fehler nach Vorlauf, Halbwertszeit der Gewichte, Anteil des Flugabstands beim nächsten Flug,
im Flotten-Szenario Fertigungswachstum gegen den gemessenen Takt, Wartungszeiten gegen echte Wiederholungsflüge und die Termine der Startplätze.
Außerdem die festen 30, 45 oder 60 Tage für wiederverwendete Fahrzeuge bei den nahen Flügen (`src/model.py`, Funktion `sample_flight`), die im Test bis rund 150 Tage breiten Bereiche beim nächsten Flug bei viel Vorlauf und das Gewicht des NET. Die Seite zeigt ab Flug 17 einen Hinweis.

## Quellen

NextSpaceflight (Testereignisse, Checkliste, Flugergebnis), Launch Library 2 (Startliste, gestartete Flüge, Artemis), Wikipedia (Zieldaten, Fahrzeuglisten),
SpaceX (spacex.com), FAA (Mitteilungen, TFR-Liste, Betriebsplan), Stadt Starbase (Strand und Highway 4), NASASpaceflight (nur Überschriften) sowie von Hand zusammengetragene Berichte. Abrufe erfolgen selten und anonym.
Privates Projekt, nicht mit SpaceX verbunden.
