# Changelog

Alle Änderungen je Version, auf Deutsch und Englisch. Neue Einträge kommen
unter „Unveröffentlicht"; eine Version entsteht nur bei „release und push".

## Unveröffentlicht

## 0.4.0 – 2026-11-29

### Deutsch

#### Neu

- Nur noch sichtbare Beatera-Geräte erscheinen als Media Player: Apps sind es von sich aus, Browser
  nur, wenn man es dort einschaltet. Geräte, die unsichtbar geschaltet werden oder nicht mehr
  existieren (etwa alte Browser-Tabs), verschwinden samt Entität von selbst. Ein Gerät, das nur
  gerade aus ist, bleibt. Braucht Beatera 0.31.0.
- Nicht mehr vorhandene Beatera-Geräte lassen sich in Home Assistant von Hand löschen.

### English

#### New

- Only visible Beatera devices still appear as media players: apps are by themselves, browsers only
  when switched on there. Devices that are switched to hidden or no longer exist (old browser tabs,
  say) disappear together with their entity by themselves. A device that is merely off stays.
  Needs Beatera 0.31.0.
- Beatera devices that no longer exist can be deleted by hand in Home Assistant.

## 0.3.0 – 2026-11-28

### Deutsch

#### Neu

- Modi auf fremden Lautsprechern: „Modus starten" und die Knöpfe der Modi nehmen jeden Media
  Player (Sonos, Chromecast …). Lautstärke und Einblenden werden gesetzt, die Titel laufen
  nacheinander, die Liste wird nachgefüllt, bis der Lautsprecher gestoppt wird oder etwas anderes
  spielt. Die Player der Knöpfe stellt man in den Optionen der Integration ein.
- Wer ist wer: In den Optionen lassen sich Personen aus Home Assistant Beatera-Benutzern zuordnen.
  Was eine Person auf einem fremden Lautsprecher startet, zählt für diesen Benutzer, mit dessen
  Rechten. Automationen nennen die Person im neuen Feld „Person" von „Modus starten".
- Musik auf fremden Lautsprechern erscheint in Beatera in Verlauf und Statistik, mit dem Namen des
  Lautsprechers.
- Vorlage „Modus beim Heimkommen": auch für fremde Lautsprecher; die Musik zählt für die Person,
  die heimkommt.

#### Behoben

- Umgewandelte Titel werden dem Lautsprecher mit dem richtigen Format angekündigt (AAC bzw. FLAC
  statt MP3).

Braucht Beatera in der Version nach 0.29.

### English

#### New

- Modes on other speakers: "Start mode" and the mode buttons take any media player (Sonos,
  Chromecast …). Volume and fade-in are set, the songs play one after the other, and the list is
  kept filled until the speaker is stopped or plays something else. The players of the buttons are
  set in the options of the integration.
- Who is who: in the options, persons of Home Assistant can be assigned to Beatera users. What a
  person starts on another speaker counts for that user, with that user's rights. Automations name
  the person in the new field "Person" of "Start mode".
- Music on other speakers shows up in Beatera's history and statistics, with the name of the
  speaker.
- Blueprint "Mode on arrival": also for other speakers; the music counts for the person who gets
  home.

#### Fixed

- Converted songs are announced to the speaker with the right format (AAC or FLAC instead of MP3).

Needs Beatera in the version after 0.29.

## 0.2.2 – 2026-11-27

### Deutsch

#### Geändert

- HACS zeigt Updates mit Versionsnummer (z. B. 0.2.1) statt eines Codes und bietet nur
  freigegebene Versionen an; die Änderungen stehen im Update-Dialog.

### English

#### Changed

- HACS shows updates with a version number (e.g. 0.2.1) instead of a code and offers only released
  versions; the changes are shown in the update dialog.

## 0.2.1 – 2026-11-27

### Deutsch

#### Neu

- Beatera-Logo in Home Assistant und HACS (ab Home Assistant 2026.3).

### English

#### New

- Beatera logo in Home Assistant and HACS (from Home Assistant 2026.3).

## 0.2.0 – 2026-11-26

### Deutsch

#### Neu

- Einrichten mit dem Kopplungscode aus Beatera (Profil → Home Assistant) statt mit einem Schlüssel.
- Modi: ein Knopf je Beatera-Modus und die Aktion „Modus starten" mit Player, Lautstärke, Zufall und
  Einblenden; Vorlage „Modus beim Heimkommen".
- Durchsagen und Sprachausgabe (`tts.speak`) auf Beatera-Playern.
- Aktion „Alles pausieren".
- Player anderer Haushaltsmitglieder, die das in Beatera erlauben, mit ihrem Namen.

### English

#### New

- Set up with the pairing code from Beatera (Profile → Home Assistant) instead of a key.
- Modes: a button for every Beatera mode and the action "Start mode" with players, volume, shuffle
  and fade; blueprint "Mode on arrival".
- Announcements and speech (`tts.speak`) on Beatera players.
- Action "Pause everything".
- Players of other people in the household who allow it in Beatera, with their name.

## 0.1.0 – 2026-11-26

### Deutsch

#### Neu

- Erste Fassung: Einrichtung mit Adresse und Schlüssel, Player je geöffnetem Beatera-Gerät mit
  Steuerung und Medienauswahl, Musik von Beatera auf anderen Lautsprechern, Ereignisse bei Start,
  Pause, Fortsetzen und Ende, Sensoren, Knopf „Scan starten", Vorlage „Licht beim Film".

### English

#### New

- First version: set up with address and key, a player for every open Beatera device with
  controls and media browser, music from Beatera on other speakers, events on start, pause,
  resume and end, sensors, button "Start scan", blueprint "Light during films".
