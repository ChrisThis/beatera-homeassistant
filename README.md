# Beatera für Home Assistant

Verbindet [Beatera](https://github.com/ChrisThis/beatera), die selbst gehostete Mediathek für Musik
und Video, mit Home Assistant.

## Was es kann

- **Player je Gerät:** Jeder Browser und jede App, in der Beatera gerade offen ist, erscheint als
  Media Player: Titel, Bild, Position, Lautstärke; Abspielen, Pause, Stopp, Weiter, Zurück, Spulen,
  Lautstärke. Über die Medienauswahl lassen sich Filme, Serien, Alben und Playlists starten.
- **Musik auf anderen Lautsprechern:** Unter *Medien → Beatera* lassen sich Titel auf Sonos,
  Chromecast und jedem anderen Player von Home Assistant abspielen.
- **Ereignisse** `beatera_event` sofort bei Start, Pause, Fortsetzen und Ende einer Wiedergabe sowie
  nach einem Scan (`event`: `playback.started` …, `type`: `movie`, `episode`, `recording` …,
  dazu `user`, `title`, `session`, `position`).
- **Modi („Beatera-Szenen"):** in Beatera unter *Profil → Home Assistant* angelegt; je Modus ein
  Knopf, dazu die Aktion `beatera.start_mode` (Player, Lautstärke, Zufall, Einblenden wählbar).
  Ein Modus läuft auf Beatera-Playern **und auf jedem anderen Media Player** (Sonos, Chromecast …),
  siehe unten.
- **Wer ist wer:** Personen aus Home Assistant lassen sich Beatera-Benutzern zuordnen; was eine
  Person auf einem fremden Lautsprecher startet, zählt dann für diesen Benutzer, siehe unten.
- **Durchsagen:** Töne und Sprachausgabe (`tts.speak`) auf Beatera-Playern; danach läuft weiter, was
  vorher lief. Home Assistant schickt den Ton an Beatera (höchstens 10 MB).
- **Alles pausieren:** Aktion `beatera.pause_all`.
- **Geräte des Haushalts:** Mit einem Admin-Konto erscheinen auch die Player der Personen, die das
  im Profil erlaubt haben (nie Kinderkonten).
- **Sensoren:** Spielt gerade (mit Liste, was wo läuft), Mediendateien je Bibliothek, Version; für
  Admins aktive Umwandlungen, Arbeit im Hintergrund, Scan läuft, Knopf „Scan starten".
- **Vorlagen:** „Licht beim Film" (Licht aus beim Start, gedimmt bei Pause, an am Ende) und
  „Modus beim Heimkommen" (vorgemerkter Modus startet, sobald jemand heimkommt, auch auf dem
  Sonos).

## Einrichten

1. In HACS dieses Repository als *benutzerdefiniertes Repository* (Typ Integration) hinzufügen,
   installieren, Home Assistant neu starten.
2. In Beatera: *Profil → Home Assistant → Kopplungscode erstellen* (gilt 10 Minuten, einmal).
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → Beatera*: Adresse (z. B.
   `https://beatera.example.org`) und den Kopplungscode eingeben.

Das Logo bringt die Integration selbst mit (Ordner `brand/`); Home Assistant zeigt es ab Version
2026.3, ältere Versionen zeigen einen Platzhalter.

Statt des Codes geht auch ein Schlüssel aus *Profil → Apps und Zugänge* (Rechte **Lesen** und
**Abspielen**, für sofortige Ereignisse und Scans dazu **Verwaltung**). Kopplungscode und Modi
brauchen Beatera 0.20 oder neuer.

Für sofortige Ereignisse muss Beatera Home Assistant erreichen können (im selben Netz meist
gegeben) und Home Assistant seine eigene Adresse kennen (*Einstellungen → System → Netzwerk*).
Ohne das fragt die Integration alle 15 Sekunden nach.

## Modi auf fremden Lautsprechern

`beatera.start_mode` nimmt als Player jeden Media Player. Für Beatera-Player ändert sich nichts.
Bei jedem anderen holt die Integration die Titel des Modus als Liste von Stream-Adressen bei
Beatera und gibt sie dem Lautsprecher:

- Lautstärke wird gesetzt und, wenn der Modus das vorsieht, schrittweise eingeblendet (nur bei
  Playern, die eine Lautstärke annehmen).
- Player mit Warteschlange (z. B. Sonos) bekommen den ersten Titel und zwei weitere dahinter; die
  Liste wird nachgefüllt, während sie läuft. Player ohne Warteschlange bekommen den nächsten Titel,
  sobald der laufende zu Ende ist.
- Nachgefüllt wird, bis die Liste zu Ende ist (ein Radio-Modus endet nicht), bis jemand den
  Lautsprecher stoppt oder dort etwas anderes startet.
- Jeder Titel wird Beatera gemeldet und steht dort in Verlauf und Statistik, mit dem Namen des
  Lautsprechers als Gerät.
- „Wenn schon etwas läuft": *Weiterlaufen lassen* startet nichts; *Hinten anhängen* geht nur bei
  Playern mit Warteschlange (sonst läuft weiter, was läuft).

```yaml
# Modus beim Heimkommen auf dem Sonos
triggers:
  - trigger: state
    entity_id: person.anna
    to: home
actions:
  - action: beatera.start_mode
    data:
      mode: Romantik
      entity_id: [media_player.sonos_wohnzimmer]
      person: "{{ trigger.entity_id }}"
      volume: 25
      fade: 15
```

Die Antwort der Aktion nennt je Player das Ergebnis: `started`, `appended`, `kept`, `empty`
(nichts Spielbares), `unavailable`, `unsupported` (der Player kann keine Medien abspielen) oder
`failed` (der Player hat den Titel nicht angenommen).

Den Knöpfen der Modi gibt man ihre Player unter *Einstellungen → Geräte & Dienste → Beatera →
Konfigurieren → Player der Modus-Knöpfe*.

## Wer ist wer

Unter *Einstellungen → Geräte & Dienste → Beatera → Konfigurieren → Wer ist wer* wählt man zu jeder
Person aus Home Assistant einen Beatera-Benutzer. Die Liste liegt in Beatera und lässt sich dort von
einem Admin auch unter *Profil → Home Assistant* bearbeiten. Zur Wahl stehen der Besitzer des
Schlüssels und, wenn Home Assistant mit einem Admin-Konto verbunden ist, alle, die im Profil
**„Home Assistant der Verwaltung darf meine Geräte sehen und steuern"** angehakt haben; nie
Kinderkonten.

Startet eine Person danach einen Modus oder einen Titel aus *Medien → Beatera* auf einem fremden
Lautsprecher, zählt das für ihren Beatera-Benutzer, mit dessen Rechten: Was dieser Benutzer nicht
sehen darf, spielt nicht. Wer die Person ist, weiß die Integration so:

- bei Aktionen aus der Oberfläche: der angemeldete Home-Assistant-Benutzer und die Person, die zu
  ihm gehört;
- in Automationen und Skripten gibt es keinen Benutzer: dort das Feld `person` der Aktion
  `beatera.start_mode` setzen (die Vorlage „Modus beim Heimkommen" nimmt die Person, die heimkommt);
- sonst, oder wenn die Person niemandem zugeordnet ist: wie bisher für den Besitzer des Schlüssels.

## Grenzen

- Ein Player erscheint nur, solange Beatera in diesem Browser bzw. dieser App offen ist. Jeder
  Browser-Tab ist ein eigener Player.
- Auf fremden Lautsprechern nur Musik (einzelne Titel und Modi) und Radiosender eines Modus; Filme
  laufen über die eigenen Player von Beatera. Titelbilder zeigt der Lautsprecher nicht.
- Auf Beatera-eigenen Playern zählt eine Wiedergabe weiter für die Person, der das Gerät gehört;
  die Zuordnung „Wer ist wer" gilt für fremde Lautsprecher.
- Beim Durchsuchen von *Medien → Beatera* verrät Home Assistant nicht, wer schaut: Die Liste zeigt,
  was der Besitzer des Schlüssels sehen darf; abgespielt wird nur, was die Person darf.
- Stream-Adressen gelten 12 Stunden. Ein Lautsprecher, der länger pausiert war, spielt die schon
  übergebenen Titel nicht mehr; den Modus dann neu starten.
- Ob etwas anderes den Lautsprecher übernommen hat, erkennt die Integration an dem, was der Player
  über den laufenden Titel meldet. Meldet ein Player nichts, hört das Nachfüllen erst auf, wenn er
  gestoppt wird. Nach einem Neustart von Home Assistant wird ein laufender Modus nicht weiter
  nachgefüllt.
- Titel, die Beatera für den Lautsprecher erst umwandeln muss (z. B. WMA, ALAC), kommen in einem
  Modus später an die Reihe, sobald die Umwandlung fertig ist.
- Modi auf fremden Lautsprechern und „Wer ist wer" brauchen Beatera ab der Version nach 0.29.
- Noch nicht: Gruppen und synchrones Abspielen (mit der Beatera-App).
