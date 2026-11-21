# Datenschutz-Folgenabschätzung: Privatier vor einem KI-Dienst

Eine Vorlage für ein Forschungsprojekt (Art. 35 DSGVO). Füllen Sie die Felder mit **[…]** aus. Die Angaben zu
Privatier sind aus [datenschutz.md](datenschutz.md) übernommen; prüfen Sie sie für die verwendete Version. Diese
Vorlage ersetzt nicht die Beratung durch Ihre Datenschutzbeauftragten.

Englische Fassung: [dpia-template.md](dpia-template.md).

## 1. Das Projekt

| | |
|---|---|
| Projekttitel | **[…]** |
| Verantwortliche Stelle | **[…]** |
| Verantwortliche Forscherin / verantwortlicher Forscher | **[…]** |
| Datenschutzbeauftragte beteiligt | **[…]**, am **[Datum]** |
| Ethikvotum | **[Kommission, Nummer, Datum]** |
| Datenquelle | **[z. B. Krankenakten, Studiendatenbank, Register]** |
| Anzahl der Personen in den Daten | **[…]** |
| Arten von Daten | **[z. B. Diagnosen, Operationen, Verläufe, Datumsangaben, Laborwerte]** |
| Besondere Kategorien (Art. 9) | Gesundheitsdaten: **[ja / nein]**; andere: **[…]** |

## 2. Ablauf, Schritt für Schritt

| Schritt | Wo | Daten | Werkzeug |
|---|---|---|---|
| 1. Projektordner schützen | Mac der Forschenden, offline | Originaldaten | Privatier, Stufe **[1–4]** |
| 2. Kopie durchsehen | Mac der Forschenden | Geschützte Kopie | Durchsicht, Stichprobe in Privatier |
| 3. Kopie hochladen | **[KI-Dienst, Anbieter, Land]** | Geschützte Kopie | **[z. B. Weboberfläche, API]** |
| 4. Auswertung durch die KI | **[Anbieter]** | Geschützte Kopie | **[…]** |
| 5. Echte Werte einsetzen (nur Stufe 1 und 2) | Mac der Forschenden, offline | Ergebnisse | Privatier |

Zweck der Nutzung des KI-Dienstes: **[z. B. statistische Auswertung, Programmcode, Zusammenfassung]**.

## 3. Notwendigkeit und Verhältnismäßigkeit

- Warum diese Daten für den Zweck nötig sind: **[…]**
- Warum nicht die Originaldaten hochgeladen werden: Merkmale werden zuvor durch Codes ersetzt (Datenminimierung,
  Art. 5 Abs. 1 lit. c; Pseudonymisierung, Art. 25 und 89 Abs. 1).
- Warum diese Stufe gewählt wurde: **[z. B. Stufe 1, weil genaue Daten für eine Überlebenszeitanalyse nötig sind]**
- Spalten, die entfernt oder gar nicht hochgeladen werden: **[…]**
- Rechtsgrundlage für Schritt 1: **[z. B. Art. 6 Abs. 1 lit. e und Art. 9 Abs. 2 lit. j mit § 27 BDSG / Landesrecht]**
- Rechtsgrundlage und Vertrag für Schritt 3, falls die Kopie für den Anbieter personenbezogen ist (siehe 4):
  **[Vertrag nach Art. 28 mit …; Übermittlungsinstrument für Drittländer: …]**
- Wie lange Kopie, Schlüssel und Ergebnisse aufbewahrt werden: **[…]**

## 4. Ist die hochgeladene Kopie für den KI-Anbieter personenbezogen?

Zu entscheiden mit den Datenschutzbeauftragten.

| Frage | Antwort |
|---|---|
| Verwendete Stufe | **[…]** |
| Erhält der Anbieter den Schlüssel? | Nein. Der Schlüssel bleibt verschlüsselt auf dem Mac der Forschenden. |
| Ergebnis der Prüfung durch Privatier (beim Erstellen der Kopie angezeigt) | **[Bezeichnung, z. B. „Pseudonymised: still personal data" oder „Anonymous (level 4)"]** |
| Anteil der Patienten, die sich noch herausgreifen lassen (Geschlecht, Alter, Daten) | **[aus dem Fenster „Protection"]** |
| Seltene klinische Werte, an denen jemand Patienten erkennen könnte? | **[…]** |
| Freitext oder Briefe in der Kopie? | **[…]** |
| Könnte der Anbieter die Kopie mit anderen Daten verknüpfen, die er hat? | **[…]** |
| Ergebnis | **[für den Anbieter personenbezogen / nicht personenbezogen, mit Begründung]** |

Hinweis: Der Gerichtshof der EU hat entschieden, dass pseudonymisierte Daten für einen Empfänger, der keine
vernünftigen Mittel zur Re-Identifizierung hat, nicht personenbezogen sein müssen (C-413/23 P, EDSB/SRB, 2025). Ob
das zutrifft, hängt von den Antworten oben ab.

## 5. Risiken für die Personen in den Daten

| Risiko | Wahrscheinlichkeit | Schwere | Maßnahmen | Restrisiko |
|---|---|---|---|---|
| Ein Merkmal wird übersehen und hochgeladen | **[…]** | **[…]** | Regeln und lokale KI; Durchsicht der Kopie; Stichprobe; Stufe 3 oder 4 bei Freitext | **[…]** |
| Ein Patient wird über seltene Werte erkannt | **[…]** | **[…]** | Höhere Stufe; seltene Spalten in der Prüfung ankreuzen; Spalten weglassen | **[…]** |
| Der Schlüssel geht verloren oder wird gestohlen | **[…]** | **[…]** | Verschlüsselt (AES-256-GCM, scrypt); starkes Passwort; bleibt auf dem Mac; kein Schlüssel auf Stufe 3 und 4 | **[…]** |
| Die wiederhergestellten Ergebnisse werden weitergegeben | **[…]** | **[…]** | Liegen in `Privatier/Restored`; die App warnt, dass sie echte Daten enthalten | **[…]** |
| Der Mac der Forschenden geht verloren | **[…]** | **[…]** | **[FileVault, Bildschirmsperre, Geräterichtlinie der Einrichtung]** | **[…]** |
| Der Anbieter nutzt hochgeladene Daten zum Training | **[…]** | **[…]** | **[Vertragsbedingungen, Einstellung ohne Training]** | **[…]** |
| Privatier selbst sendet Daten | Sehr gering | Hoch | Keine Netzwerk-Berechtigung: macOS lehnt jede Verbindung ab; quelloffen | Sehr gering |

## 6. Getroffene Maßnahmen

- Privatier: Verarbeitung nur auf dem Gerät, keine Netzwerk-Berechtigung, App Sandbox, verschlüsselter Schlüssel,
  Protokoll mit Prüfsummen, Originale unverändert, Unklares getrennt gehalten und erfragt.
- Organisatorisch: **[Schulung, wer den KI-Dienst nutzen darf, Kontoeinstellungen, Freigabeverfahren]**
- Gerät: **[FileVault, Updates, Bildschirmsperre]**

## 7. Ergebnis

| | |
|---|---|
| Restrisiko vertretbar? | **[ja / nein]** |
| Vorherige Konsultation der Aufsichtsbehörde nötig (Art. 36)? | **[ja / nein]** |
| Stellungnahme der Datenschutzbeauftragten | **[…]** |
| Freigegeben von | **[Name, Funktion, Datum]** |
| Nächste Überprüfung | **[…]** |
