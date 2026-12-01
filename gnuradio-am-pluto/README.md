# Émetteur AM pour GNU Radio + ADALM-Pluto

Émetteur en **modulation d'amplitude classique** (double bande latérale avec
porteuse, DSB-FC) pour la radio logicielle **ADALM-Pluto** d'Analog Devices.
Le signal émis se reçoit avec n'importe quel récepteur AM (SDR++, SDR#, GQRX
avec une clé RTL-SDR, scanner, etc.).

| Fichier | Rôle |
|---|---|
| `am_tx_pluto.grc` | Flowgraph GNU Radio Companion avec interface graphique : tonalité ou fichier WAV, réglages en direct, spectre et enveloppe. |
| `am_tx_pluto_micro.grc` | Même émetteur, alimenté par le **microphone** (carte son). |
| `am_tx_pluto.py` | Version en ligne de commande, sans interface graphique (tonalité, WAV ou micro). Idéale pour un Raspberry Pi. |
| `audio_test.wav` | Petite mélodie de test (48 kHz, mono) utilisée par le mode « Fichier WAV ». |

## Principe

```
 Tonalité ─┐
           ├─ Sélecteur ─ Gain ─ Écrêteur ─ Passe-bande ─ ×m ─ +1 ─ ×0,5 ─ Sur-échantillonnage ─ Réel→Complexe ─ Pluto
 WAV ──────┘                     [-1, 1]    100 Hz–5 kHz       (porteuse)        48 kHz → 2,304 MHz      (I, Q = 0)
```

Le signal en bande de base vaut **0,5 · (1 + m · x(t))** :

* `x(t)` est l'audio, limité à [-1, 1] par l'écrêteur, ce qui évite la
  surmodulation même si le gain audio est trop fort ;
* `m` est l'indice de modulation (0,8 par défaut ; 1 = 100 %) ;
* le `+1` est la **porteuse** ; le facteur 0,5 garde le crête à 0,5 · (1 + m) ≤ 1,
  donc le convertisseur du Pluto ne sature pas ;
* le passe-bande, placé **après** l'écrêteur, supprime le continu et limite la
  bande occupée à **2 × la coupure haute** (10 kHz par défaut, comme la
  radiodiffusion AM), même quand l'audio sature : pas de débordement sur les
  canaux voisins.

Ce signal est réel : son spectre est symétrique autour de 0 Hz. Le Pluto le
transpose à la fréquence porteuse, ce qui donne exactement une porteuse
entourée de deux bandes latérales.

## Prérequis

* **GNU Radio 3.10 ou plus récent** (le support du Pluto, `gr-iio`, est inclus).
  * Ubuntu 24.04 / Debian 12 : `sudo apt install gnuradio`
  * Windows / macOS : [radioconda](https://github.com/ryanvolz/radioconda)
* Le Pluto branché en USB. Vérifiez qu'il est détecté :
  ```bash
  iio_info -s          # doit lister « PlutoSDR » (usb:x.y.z)
  ping 192.168.2.1     # le Pluto est aussi joignable en réseau sur USB
  ```
* Pour recevoir et vérifier : un autre récepteur (RTL-SDR, second SDR, scanner…).

## Utilisation avec GNU Radio Companion

```bash
cd gnuradio-am-pluto
gnuradio-companion am_tx_pluto.grc
```

Puis **Exécuter** (F6). La fenêtre propose :

| Réglage | Effet |
|---|---|
| Fréquence porteuse (Hz) | Fréquence d'émission, modifiable en direct (Entrée pour valider). |
| Source audio | Tonalité de test ou fichier WAV (`audio_test.wav` par défaut). |
| Fréquence de la tonalité | 100 Hz à 4 kHz. |
| Gain audio | Volume avant l'écrêteur. Au-delà de 1, l'audio commence à être écrêté. |
| Indice de modulation m | Profondeur de modulation (0 = porteuse seule, 1 = 100 %). |
| Coupure haute audio | Bande passante audio ; la bande occupée vaut le double. |
| Atténuation émission | 0 dB = puissance maximale du Pluto (quelques milliwatts), 89,75 dB = minimum. |

Variables à adapter directement dans le flowgraph :

* `wav_file` : votre fichier WAV, **mono, 48 kHz** (sinon le son sera trop
  aigu ou trop grave ; le script en ligne de commande, lui, accepte tout).
  Conversion rapide : `ffmpeg -i musique.mp3 -ac 1 -ar 48000 musique.wav`
* `pluto_uri` : vide pour la détection automatique, sinon par exemple
  `'ip:192.168.2.1'` ou `'usb:1.2.5'` (voir `iio_info -s`).
* `samp_rate` : 2,304 MHz par défaut ; doit rester un multiple de 48 000.

### Version microphone

```bash
gnuradio-companion am_tx_pluto_micro.grc
```

Même interface, mais l'audio vient de la carte son. Si le périphérique par
défaut ne convient pas, renseignez le champ *Device Name* du bloc *Audio Source*
(par exemple `hw:1,0` ou `pulse`). Utilisez un casque pour éviter l'effet Larsen
si vous écoutez le récepteur à proximité.

> La carte son et le Pluto ont chacun leur horloge : des « U » (underflow) ou
> « aO » (overflow) peuvent apparaître de temps en temps dans la console.
> C'est normal et sans conséquence audible notable.

## Utilisation en ligne de commande

```bash
# Tonalité 1 kHz sur 433,92 MHz, atténuation 20 dB (réglages par défaut)
python3 am_tx_pluto.py

# Microphone sur 434,5 MHz, plus de puissance
python3 am_tx_pluto.py --source mic --freq 434.5e6 --atten 10

# Fichier WAV quelconque (44,1 kHz, stéréo… : converti automatiquement)
python3 am_tx_pluto.py --source wav --wav musique.wav

# Bande plus étroite (voix uniquement, 6 kHz occupés) et modulation à 90 %
python3 am_tx_pluto.py --source mic --high-cut 3000 --low-cut 300 --mod-index 0.9

# Pluto à une adresse précise
python3 am_tx_pluto.py --uri ip:192.168.2.1

# Test SANS Pluto : écrit 2 s d'IQ (complex64) dans un fichier
python3 am_tx_pluto.py --output test.cfile --duration 2
```

`python3 am_tx_pluto.py --help` liste toutes les options. Ctrl+C arrête l'émission.

Le fichier produit par `--output` peut être relu dans GNU Radio (*File Source*,
type complex, 2,304 MHz) ou dans un logiciel SDR pour vérifier le signal.

## Vérifications effectuées

Testé avec GNU Radio 3.10.9 (sans Pluto : sortie dans un fichier IQ, puis
analyse spectrale) :

* tonalité 1 kHz, m = 0,8 : profondeur de modulation mesurée 0,800, bandes
  latérales à −8,0 dBc (théorie : 20·log10(m/2) = −8,0 dB) ;
* aucune émission au-delà de ±6 kHz (< −90 dBc), y compris avec le gain audio
  poussé à 3 (audio fortement écrêté) ;
* WAV stéréo à 44,1 kHz correctement converti en mono 48 kHz ;
* les deux flowgraphs GRC compilent (`grcc`) et tous les réglages de
  l'interface (fréquence, atténuation, source, m, filtre) sont bien appliqués
  en direct.

L'émission réelle par le Pluto n'a pas pu être testée ici (pas de matériel) :
faites un premier essai à faible puissance avec un récepteur à proximité.

## Fréquences utilisables

* **Pluto d'origine : 325 MHz – 3,8 GHz.**
* Pluto « débridé » en AD9364 : **70 MHz – 6 GHz**. La manipulation (via SSH,
  mot de passe `analog`) est décrite sur le
  [wiki Analog Devices](https://wiki.analog.com/university/tools/pluto/users/customizing) :
  ```bash
  ssh root@192.168.2.1
  fw_setenv attr_name compatible
  fw_setenv attr_val ad9364
  reboot
  ```
  (la commande exacte dépend de la version du firmware, vérifiez sur le wiki).
* Les grandes ondes / ondes moyennes / ondes courtes (radiodiffusion AM, < 30 MHz)
  sont **hors de portée** du Pluto, même débridé.

## Réglementation et sécurité — à lire

Émettre est réglementé (en France : ANFR / ARCEP). En particulier :

* **Sans licence radioamateur**, restez dans une bande ISM / appareils de faible
  portée, par exemple **433,05 – 434,79 MHz**, avec une puissance très faible
  (au plus 10 mW PAR, rapport cyclique limité) : c'est pourquoi la fréquence
  par défaut est 433,92 MHz avec 20 dB d'atténuation. Vérifiez les conditions
  exactes de la bande que vous utilisez.
* **Avec une licence radioamateur**, l'AM est utilisable par exemple en
  bande 70 cm (430 – 440 MHz) ou, avec un Pluto débridé, en 2 m (144 – 146 MHz),
  selon le plan de bande.
* **N'émettez jamais** dans la bande aviation (118 – 137 MHz, qui est pourtant en AM),
  sur les fréquences de radiodiffusion, de secours ou de téléphonie.
* La sortie du Pluto n'est pas filtrée : elle contient des **harmoniques**
  (2×, 3× la fréquence). Pour une émission réelle avec antenne, ajoutez un
  filtre passe-bande adapté. Pour les essais, le plus sûr est une
  **charge fictive 50 Ω** (ou une antenne très courte) et une forte atténuation.

## Dépannage

| Problème | Solution |
|---|---|
| `No device found` / impossible d'ouvrir le Pluto | Vérifiez `iio_info -s`, renseignez `pluto_uri` / `--uri` (ex. `ip:192.168.2.1`). Sous Linux, installez les règles udev de libiio ou lancez une fois avec `sudo` pour tester. |
| Rien n'est reçu | Récepteur bien en mode **AM** avec une largeur ≥ 10 kHz ? Diminuez l'atténuation, rapprochez les appareils. Le Pluto a un léger décalage de fréquence (quelques kHz à 433 MHz) : balayez autour. |
| Son distordu | Baissez le gain audio et/ou l'indice de modulation. |
| Son trop aigu / grave en mode WAV (GRC) | Le WAV n'est pas en 48 kHz : convertissez-le (voir plus haut). |
| `Wav File Source` : fichier introuvable | Lancez GRC depuis ce dossier ou mettez un chemin absolu dans `wav_file`. |
| Nombreux « U » dans la console | Le PC ne suit pas : fermez les affichages Qt ou baissez `samp_rate` (ex. 1 152 000). |
