# Wie Privatier mit Daten umgeht

Ein Merkblatt für Datenschutzbeauftragte, Ethikkommissionen und IT-Sicherheit. Version 0.1 der Mac-App.
Englische Fassung: [data-protection.md](data-protection.md). Eine Vorlage für die Datenschutz-Folgenabschätzung:
[dsfa-vorlage.md](dsfa-vorlage.md).

## Was Privatier ist

Privatier ist eine Desktop-App für macOS. Eine Forscherin oder ein Forscher fügt einen Projektordner hinzu (Excel,
SPSS, CSV, Word, PDF, Text) und erhält eine geschützte Kopie, in der Namen, Geburtsdaten, IDs, Adressen und ähnliche
Merkmale durch Codes ersetzt sind. Diese Kopie kann dann mit einem KI-Dienst verwendet werden. Danach kann Privatier
die echten Werte wieder in die Ergebnisse einsetzen.

Privatier ist kein Medizinprodukt: Es stellt keine Diagnosen, behandelt nicht und unterstützt keine klinischen
Entscheidungen. Es verarbeitet Forschungsdaten auf dem eigenen Rechner der Forschenden.

## Wo Daten verarbeitet werden

| Frage | Antwort |
|---|---|
| Wo findet die Verarbeitung statt? | Nur auf dem Mac der Forschenden. |
| Nutzt die App das Internet? | Nein. Die App hat keine Netzwerk-Berechtigung, daher lehnt macOS jede Verbindung ab, die sie versucht. Das kann jede Person prüfen: `codesign -d --entitlements - /Applications/Privatier.app` zeigt keinen Netzwerk-Eintrag. Der Selbsttest der App bestätigt, dass macOS eine Verbindung ablehnt. |
| Gibt es Telemetrie, ein Konto oder automatische Updates? | Nein. |
| Welche KI nutzt Privatier selbst? | Ein lokales Modell zur Namenserkennung (GLiNER, `urchade/gliner_multi_pii-v1`, Apache 2.0), das in der App enthalten ist und auf dem Mac läuft. Nichts wird versendet. |
| Welche Dateien kann die App öffnen? | Nur die Ordner, die hinzugefügt wurden (macOS App Sandbox). Der Rest des Rechners bleibt ihr verschlossen, durchgesetzt von macOS. |
| Werden die Originaldateien verändert? | Nie. Privatier legt im Projekt einen Ordner `Privatier` an und schreibt nur dort. |

## Was Privatier schreibt

Im Projektordner:

```
Projekt/
  Privatier/
    Key - keep private/     key.vault, audit.jsonl, privacy_report.txt
    Projekt_pseudonymised/  die geschützte Kopie (ein Ordner je Kopie)
    Restored/               Ergebnisse mit den echten Werten
```

| Datei | Inhalt | Personenbezogene Daten? |
|---|---|---|
| `key.vault` | Die Zuordnung von Codes zu echten Werten und die vollständigen Geburtsdaten. Verschlüsselt mit AES-256-GCM; der Schlüssel wird mit scrypt aus dem Passwort abgeleitet. Ohne Passwort nicht lesbar; ein verlorenes Passwort lässt sich nicht wiederherstellen. | Ja, verschlüsselt. |
| `audit.jsonl` | Eine Zeile je Ereignis: Datum und Uhrzeit, Dateinamen, SHA-256-Prüfsummen von Eingabe und Ausgabe, Anzahlen je Art von Wert, die vergebenen Codes, die Privatier-Version, der Mac-Benutzername und der Rechnername. Keine Werte aus den Daten. Fehler werden nur mit ihrer Art festgehalten. | Keine Werte aus den Daten. Nennt Benutzerkonto und Rechner der Forschenden. |
| `privacy_report.txt` | Nur Anzahlen und Spaltennamen. | Keine Werte. Spaltennamen können in seltenen Fällen selbst aufschlussreich sein. |
| Die Kopie | Die Daten mit ersetzten Merkmalen, auf der gewählten Stufe (unten). | Auf Stufe 1 und 2: ja, pseudonymisiert. |
| `Restored/` | Ergebnisse mit den echten Werten. | Ja, im Klartext. |

Außerhalb des Projekts, im eigenen Bereich der App (`~/Library/Containers/org.privatier.app/`), speichert die App die
Liste der hinzugefügten Ordner (Name, Pfad und die macOS-Erlaubnis, jeden wieder zu öffnen) sowie die Größe des
Fensters und seiner Spalten. Keine Daten aus den Dateien.

Was auf dem Bildschirm erscheint (die gefundenen Werte, die Fragen zu Personen), bleibt auf dem Bildschirm. Es wird
in keine Datei und kein Protokoll geschrieben.

## Die vier Stufen

| | 1. Pseudonymisiert (Standard) | 2. Weniger Detail | 3. Stark reduziert | 4. Anonymisierungsversuch |
|---|---|---|---|---|
| Namen und IDs | Codes | Codes | Zufallscodes | Zufallscodes |
| Schlüssel | Bleibt | Bleibt | Keiner | Keiner |
| Datumsangaben | Genau | Monat und Jahr | Jahr | Entfernt |
| Alter | Genau | Genau | 10-Jahres-Gruppen | 10-Jahres-Gruppen |
| Geburtsdatum | Jahr (volles Datum im Schlüssel) | Jahr (volles Datum im Schlüssel) | Jahrzehnt | Jahrzehnt |
| Freitext-Spalten | Namen ersetzt | Namen ersetzt | Geleert | Geleert |
| Briefe (Word, PDF, Text) | Namen ersetzt | Namen ersetzt | Weggelassen | Weggelassen |
| Patienten, die weiter auffallen | Unverändert | Unverändert | Unverändert | Angaben geleert |

Auf Stufe 1 kommt jede Zelle einer Spalte, die niemanden identifiziert, genau so heraus, wie sie hineinging.

### Wann Privatier „anonym" sagt

Nur auf Stufe 4, nur nach Prüfung der geschriebenen Dateien, und nur wenn jeder Patient Geschlecht, Alter und jede
Datumsspalte mit mindestens vier anderen teilt, in jeder Tabelle (auch wenn Tabellen verknüpft werden), jede Tabelle
geprüft werden konnte und kein Freitext, keine Briefe, kein Schlüssel, keine ungeprüften Makros und keine
aufschlussreichen Dateinamen bleiben. Sonst heißt das Ergebnis „Weniger Detail, nicht anonym", mit Begründung.
Privatier trifft keine rechtliche Entscheidung: Weitere klinische Spalten werden nur verglichen, wenn sie angekreuzt
werden. Wer einen seltenen Wert kennt, könnte einen Patienten also trotzdem erkennen.

## Punkte für die rechtliche Bewertung

Dies sind Fragen an die Datenschutzbeauftragten, keine Antworten von Privatier.

1. **Kopien der Stufen 1 und 2 sind pseudonymisierte Daten** (Art. 4 Nr. 5 DSGVO). Für die Forschenden, die den
   Schlüssel haben, bleiben sie personenbezogen (Erwägungsgrund 26).
2. **Hochladen einer Kopie zu einem KI-Dienst.** Zu prüfen ist, ob die Kopie *für den KI-Anbieter*, der keinen
   Schlüssel hat, personenbezogen ist. Der Gerichtshof der EU hat entschieden, dass pseudonymisierte Daten für einen
   Empfänger, der keine vernünftigen Mittel zur Re-Identifizierung hat, nicht personenbezogen sein müssen
   (C-413/23 P, EDSB/SRB, 2025). Ob das zutrifft, hängt von den Daten und dem Zusammenhang ab, auch von seltenen
   Werten und Freitext. Sind die Daten für den Anbieter personenbezogen, braucht es einen Vertrag nach Art. 28, eine
   Rechtsgrundlage und bei Anbietern außerhalb der EU ein Übermittlungsinstrument.
3. **Rechtsgrundlage für die Pseudonymisierung selbst.** Pseudonymisieren ist eine Verarbeitung. Für
   Gesundheitsforschung kommen Art. 9 Abs. 2 lit. j mit nationalen Forschungsvorschriften in Betracht (in Deutschland
   etwa § 27 BDSG und die Krankenhaus- und Datenschutzgesetze der Länder). Pseudonymisierung ist selbst eine Garantie
   nach Art. 89 Abs. 1.
4. **Kopien der Stufe 4** sollen anonym sein, die Prüfung umfasst aber Geschlecht, Alter und Datumsangaben (und
   angekreuzte Spalten). Ob eine Kopie der Stufe 4 rechtlich anonym ist, entscheiden die Datenschutzbeauftragten.
5. **Die Erkennung ist nicht perfekt.** Privatier findet Merkmale über Regeln und ein lokales KI-Modell. Nutzende
   werden aufgefordert, jede Kopie vor dem Hochladen durchzusehen. Mit der Stichprobe („Spot check") lässt sich ein
   möglicherweise übersehener Wert in allen Dateien suchen.

## Technische und organisatorische Maßnahmen

- Verarbeitung nur auf dem Gerät der Forschenden, ohne Netzwerkzugang (von macOS durchgesetzt).
- Zugriff nur auf selbst gewählte Ordner (macOS App Sandbox).
- Schlüsseldatei verschlüsselt (AES-256-GCM, scrypt), getrennt von der Kopie, gekennzeichnet „keep private".
- Protokoll mit Prüfsummen, sodass eine Kopie dem Lauf zugeordnet werden kann, der sie erstellt hat.
- Originale werden nie verändert; vorhandene Ergebnisse werden nie überschrieben.
- Unklares (etwa zwei Personen mit gleichem Namen) wird getrennt gehalten und erfragt, nie geraten.
- Quelloffen (Apache 2.0): Der Code kann eingesehen werden.

## Grenzen

Gemessene Erkennungsraten auf öffentlichen erfundenen Daten: [validation.md](validation.md) (englisch).


- Bilder in Word-Dokumenten werden nicht gelesen: Sie bleiben erhalten, und die App weist darauf hin. Gescannte
  PDFs enthalten keinen Text und werden mit einem Hinweis aus der Kopie weggelassen.
- Frei stehende Namen im Text ohne Anrede findet nur das lokale KI-Modell.
- Die Reihenfolge der Zeilen bleibt gleich; eine nach Datum oder Name sortierte Tabelle kann Hinweise geben.
- Version 0.1 ist noch nicht von Apple signiert (der erste Start muss in den Systemeinstellungen erlaubt werden).
