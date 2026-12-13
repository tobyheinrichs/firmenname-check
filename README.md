# firmenname-check

**Ist der Name für dein Unternehmen noch frei?**

Du willst gründen und hast ein paar Namensideen. Dieses Tool prüft sie in einem Rutsch: Markenregister, Handelsregister, Domains, GitHub und App Store.

Gemacht für **Firmen- und Markennamen**, nicht für Gamertags.

---

## Schnellstart

Du brauchst nur Python 3.12 oder neuer. Keine Installation, keine Pakete.

```bash
git clone https://github.com/tobyheinrichs/firmenname-check.git
cd firmenname-check
python3 firmenname-check.py "Nordlicht Labs" "Kiezwerk"
```

So sieht das Ergebnis aus:

```
■ Nordlicht Labs  →  PRÜFEN – ähnliche Einträge vorhanden
  ~ Marken (DPMA: DE/EU/IR): keine Marke für den ganzen Namen · aktive Marke(n) für Wortbestandteil „Nordlicht“
  ✓ Handelsregister (DE): kein eingetragenes Unternehmen gefunden
  ✓ Zefix (CH): keine Schweizer Firma gefunden
  ~ Domains: frei: nordlichtlabs.de, nordlichtlabs.eu, … · belegt: nordlichtlabs.com
  ✗ GitHub: github.com/nordlichtlabs vergeben
  ✓ App Store (DE): keine App mit diesem Namen
```

---

## Was geprüft wird

| | Quelle | Was |
|---|---|---|
| ✅ | **Markenregister (DPMA)** | Deutsche, EU- und internationale Marken mit Schutz in Deutschland |
| ✅ | **Handelsregister** | Firmen, Vereine und Genossenschaften in ganz Deutschland |
| ✅ | **Zefix** | Firmen in der Schweiz, findet auch ähnlich klingende Namen |
| ✅ | **Domains** | `.de` `.com` `.eu` `.at` `.ch` `.io` `.energy`, auf Wunsch mit Varianten |
| ✅ | **GitHub** | Ist `github.com/<name>` noch frei? |
| ✅ | **App Store** | Gibt es schon eine App mit dem Namen? |
| 🔗 | North Data, TMview, WIPO, Google, Google Play, Instagram, TikTok, LinkedIn | Nur als Link zum Selbst-Nachschauen |

**Klingt ähnlich:** Treffer, die anders geschrieben sind, aber ähnlich klingen (zum Beispiel „Links Media“ bei der Suche nach „Lynx“), werden mit **[klingt ähnlich]** markiert und nach oben sortiert. Grundlage ist die Kölner Phonetik.

**Tipp:** Bei Namen aus mehreren Wörtern wird auch jedes prägende Wort einzeln im Markenregister gesucht. Denn eine Marke „Nordlicht“ kann auch „Nordlicht Labs“ im Weg stehen. Allgemeine Wörter wie *Labs*, *Studio* oder *Digital* werden dabei übersprungen.

---

## Die Ampel

| Zeichen | Bedeutung |
|---|---|
| **✗ belegt** | Genau dieser Name ist schon als aktive Marke oder Firma eingetragen. Rechtsformen wie GmbH oder UG werden ignoriert. |
| **~ prüfen** | Es gibt ähnliche Einträge. Schau sie dir selbst an. |
| **✓ frei** | In dieser Quelle wurde nichts gefunden. |
| **? unbekannt** | Die Quelle war nicht erreichbar. Wird **nie** als „frei“ gewertet. |

Das Gesamturteil oben richtet sich nur nach **Marken- und Firmenregistern**. Domains, GitHub und App Store stehen zur Info darunter.

---

## Optionen

| Option | Beispiel | Was sie macht |
|---|---|---|
| `-f` | `-f namen.txt` | Namen aus einer Datei lesen, einer pro Zeile |
| `--klassen` | `--klassen 9,37,42` | Deine Markenklassen. Gleichnamige Marken in anderen Klassen zählen dann nur als „prüfen“. |
| `--varianten` | `--varianten` | Sucht zusätzlich ähnlich geschriebene Varianten im Markenregister, z. B. „Linx“ und „Lynks“ zu „Lynx“ |
| `--prefix` | `--prefix get,try` | Domains wie `getname.de` mitprüfen |
| `--suffix` | `--suffix=-app,hq` | Domains wie `name-app.de` mitprüfen. Das `=` ist nötig, wenn es mit `-` beginnt. |
| `--tlds` | `--tlds de,com,shop` | Andere Domain-Endungen prüfen |
| `--html` | `--html report.html` | Ergebnis als HTML-Seite speichern |
| `--json` | `--json` | Ergebnis als JSON ausgeben |

Ein Name dauert etwa 4 bis 8 Sekunden. Das Tool wartet absichtlich zwischen den Abfragen, siehe [Fair Use](#fair-use).

---

## Was das Tool nicht kann

- **Keine Rechtsberatung.** „Frei“ heißt nur: In diesen Quellen wurde nichts gefunden. Vor einer Markenanmeldung lohnt sich eine professionelle Recherche.
- **Nicht eingetragene Firmen** wie Freelancer, GbRs oder kleine Läden stehen in keinem Register. Wer einen Namen schon länger nutzt, hat trotzdem Rechte daran (§§ 5, 12 MarkenG). Deshalb lohnt sich der Google-Link.
- **Ähnlich klingende Namen** findet das Tool nur zum Teil. Die Register suchen nach Text, nicht nach Klang. `--varianten` prüft typische andere Schreibweisen im Markenregister (nicht im Handelsregister, wegen dessen Limit). Die Lautmarkierung arbeitet mit deutscher Aussprache und passt bei englischen Kunstnamen schlechter. Eigene Varianten kannst du einfach als weitere Namen mitprüfen.
- **Marken aus Österreich und der Schweiz** prüfst du am besten über den TMview-Link.
- **Firmen aus Österreich:** Das Firmenbuch ist kostenpflichtig. Nutze den North-Data-Link.
- **Bekannte Marken** sind auch außerhalb ihrer Klassen geschützt.

---

## Fair Use

Das Tool hält sich an die Regeln der jeweiligen Quellen:

| Quelle | Regel | So hält sich das Tool daran |
|---|---|---|
| Handelsregister | höchstens 60 Suchen pro Stunde | Suchen nacheinander mit Pause, höchstens 50 Namen pro Lauf |
| DPMA | höchstens 5.000 Abrufe pro Tag | etwa 2 bis 30 Abrufe pro Name, mit `--varianten` bis zu 12 mehr |
| App Store | etwa 20 Suchen pro Minute | 3 Sekunden Pause zwischen den Suchen |
| GitHub | 60 Abfragen pro Stunde ohne Login | eine Abfrage pro Name |

North Data, Google und Social Media werden absichtlich **nicht** automatisch abgefragt, wegen Nutzungsbedingungen oder Login-Pflicht.

---

## Datenschutz und Sicherheit

- Deine Namen gehen nur an die geprüften Quellen. Bei Domain-Endungen ohne eigene Abfrage-Schnittstelle (zum Beispiel `.eu`, `.io`, `.at`) zusätzlich an Cloudflare DNS. Kein Tracking, keine Speicherung.
- Keine fremden Pakete, nur die Python-Standardbibliothek.
- Nur verschlüsselte Verbindungen (HTTPS), auch bei Weiterleitungen.
- Texte von fremden Seiten werden bereinigt, bevor sie im Terminal oder im HTML-Report landen. Der Report enthält keine Skripte.

---

## Aufbau

| Datei | Aufgabe |
|---|---|
| `firmenname-check.py` | Startet das Tool ohne Installation |
| `firmennamecheck/cli.py` | Kommandozeile: Argumente lesen und prüfen |
| `firmennamecheck/runner.py` | Prüft alle Namen, jede Quelle in ihrem erlaubten Tempo |
| `firmennamecheck/source.py` | Grundlage aller Quellen, macht aus jeder Störung „unbekannt“ |
| `firmennamecheck/trademarks.py` | Markenregister (DPMA) |
| `firmennamecheck/registers.py` | Handelsregister und Zefix |
| `firmennamecheck/variants.py` | Markensuche für Schreibvarianten |
| `firmennamecheck/phonetics.py` | Klangvergleich (Kölner Phonetik) und Schreibvarianten |
| `firmennamecheck/online.py` | Domains, GitHub, App Store und Links |
| `firmennamecheck/output.py` | Ausgabe im Terminal, als HTML und als JSON |
| `firmennamecheck/model.py` | Ergebnistypen und Ampelstatus |
| `firmennamecheck/text.py` | Namen vergleichbar machen, fremde Texte bereinigen |
| `firmennamecheck/http_client.py` | Verbindungen: nur HTTPS, mit Wiederholung |

Der Code folgt strengen Stilregeln: englische Bezeichner, keine magischen Zahlen, kleine Dateien und Methoden, jede öffentliche Funktion mit Docstring, keine unterdrückten Warnungen.

## Tests

```bash
python3 -m unittest -v
```

Die Tests laufen ohne Internet.

## Lizenz

MIT
