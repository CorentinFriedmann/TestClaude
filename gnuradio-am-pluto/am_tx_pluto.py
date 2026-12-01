#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Émetteur AM (double bande latérale avec porteuse, DSB-FC) pour ADALM-Pluto.

Version en ligne de commande, sans interface graphique : pratique pour un
Raspberry Pi ou une utilisation « headless ». La version graphique se trouve
dans am_tx_pluto.grc (à ouvrir avec gnuradio-companion).

Chaîne de traitement (audio à 48 kHz) :

    source audio -> gain -> écrêteur [-1, 1] -> filtre passe-bande
      -> x indice de modulation -> + 1 (porteuse) -> x 0,5 (marge DAC)
      -> sur-échantillonnage jusqu'à samp_rate -> réel vers complexe -> Pluto

Le signal bande de base vaut 0,5 * (1 + m * x(t)) : il est réel, donc son
spectre est symétrique autour de 0 Hz. Le Pluto le transpose à la fréquence
porteuse : on obtient une porteuse et deux bandes latérales, c'est-à-dire de
l'AM classique, recevable par n'importe quel récepteur AM.

Exemples :
    # Tonalité de 1 kHz sur 433,92 MHz, puissance faible
    python3 am_tx_pluto.py

    # Microphone, fréquence choisie, atténuation 10 dB
    python3 am_tx_pluto.py --source mic --freq 434.5e6 --atten 10

    # Fichier WAV (n'importe quelle fréquence d'échantillonnage, mono ou stéréo)
    python3 am_tx_pluto.py --source wav --wav musique.wav

    # Test sans Pluto : écrit 2 s d'IQ dans un fichier (complex64)
    python3 am_tx_pluto.py --output test.cfile --duration 2
"""

import argparse
import math
import signal
import sys

from gnuradio import analog, blocks, filter, gr
from gnuradio.fft import window
from gnuradio.filter import firdes

AUDIO_RATE = 48000  # fréquence d'échantillonnage audio interne (Hz)
TX_LEVEL = 0.5      # 0,5 * (1 + m) <= 1 : pas d'écrêtage du DAC du Pluto


def build_parser():
    p = argparse.ArgumentParser(
        description="Émetteur AM pour ADALM-Pluto (GNU Radio 3.10+)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--freq", type=float, default=433.92e6,
                   help="fréquence porteuse en Hz (Pluto d'origine : 325 MHz - 3,8 GHz)")
    p.add_argument("--source", choices=("tone", "wav", "mic"), default="tone",
                   help="source audio : tonalité, fichier WAV ou microphone")
    p.add_argument("--tone-freq", type=float, default=1000.0,
                   help="fréquence de la tonalité de test en Hz")
    p.add_argument("--wav", default=None,
                   help="fichier WAV à émettre (avec --source wav), lu en boucle")
    p.add_argument("--no-loop", action="store_true",
                   help="ne pas lire le fichier WAV en boucle")
    p.add_argument("--mic-device", default="",
                   help="périphérique audio d'entrée (vide = défaut, ex. 'hw:1,0' ou 'pulse')")
    p.add_argument("--mod-index", type=float, default=0.8,
                   help="indice de modulation m (0 à 1)")
    p.add_argument("--audio-gain", type=float, default=1.0,
                   help="gain appliqué à l'audio avant l'écrêteur")
    p.add_argument("--low-cut", type=float, default=100.0,
                   help="fréquence de coupure basse de l'audio en Hz")
    p.add_argument("--high-cut", type=float, default=5000.0,
                   help="fréquence de coupure haute de l'audio en Hz "
                        "(largeur occupée = 2 x cette valeur)")
    p.add_argument("--atten", type=float, default=20.0,
                   help="atténuation d'émission du Pluto en dB (0 = puissance max, 89,75 = min)")
    p.add_argument("--samp-rate", type=int, default=2304000,
                   help="fréquence d'échantillonnage envoyée au Pluto (multiple de 48000)")
    p.add_argument("--uri", default="",
                   help="URI du Pluto (vide = détection auto, ex. 'ip:192.168.2.1' ou 'usb:1.2.5')")
    p.add_argument("--buffer-size", type=int, default=32768,
                   help="taille du tampon d'émission du Pluto (échantillons)")
    p.add_argument("--output", default=None,
                   help="écrire l'IQ (complex64) dans ce fichier au lieu d'émettre (test sans Pluto)")
    p.add_argument("--duration", type=float, default=0.0,
                   help="durée d'émission en secondes (0 = jusqu'à Ctrl+C)")
    return p


def check_args(p, a):
    if a.samp_rate % AUDIO_RATE:
        p.error("--samp-rate doit être un multiple de %d" % AUDIO_RATE)
    if not 520834 <= a.samp_rate <= 61440000:
        p.error("--samp-rate doit être compris entre 520834 et 61440000")
    if not 0.0 <= a.mod_index <= 1.0:
        p.error("--mod-index doit être compris entre 0 et 1")
    if not 0.0 <= a.atten <= 89.75:
        p.error("--atten doit être compris entre 0 et 89,75 dB")
    if not 0.0 < a.low_cut < a.high_cut < AUDIO_RATE / 2:
        p.error("il faut 0 < --low-cut < --high-cut < %d" % (AUDIO_RATE // 2))
    if a.source == "wav" and not a.wav:
        p.error("--source wav nécessite --wav FICHIER")
    if a.duration < 0:
        p.error("--duration doit être positive")
    if not a.output and not 70e6 <= a.freq <= 6e9:
        p.error("--freq hors de la plage du Pluto (70 MHz - 6 GHz, "
                "325 MHz - 3,8 GHz sans modification)")


class AmTxPluto(gr.top_block):
    def __init__(self, a):
        gr.top_block.__init__(self, "Émetteur AM ADALM-Pluto", catch_exceptions=True)
        self.args = a
        interp = a.samp_rate // AUDIO_RATE

        # ---- Source audio (float, AUDIO_RATE) ------------------------------
        audio_out = self._make_source(a)

        # ---- Mise en forme de l'audio --------------------------------------
        self.gain = blocks.multiply_const_ff(a.audio_gain)
        # Écrêteur : limite la surmodulation (enveloppe négative)
        self.clip = analog.rail_ff(-1.0, 1.0)
        # Passe-bande : supprime le continu et limite la largeur de bande
        # (placé après l'écrêteur pour filtrer aussi les harmoniques qu'il crée :
        # la bande occupée reste limitée même si l'audio sature)
        self.bpf = filter.fir_filter_fff(1, firdes.band_pass(
            1.0, AUDIO_RATE, a.low_cut, a.high_cut, 200, window.WIN_HAMMING, 6.76))

        # ---- Modulation AM : 0,5 * (1 + m * x) ------------------------------
        self.mod = blocks.multiply_const_ff(a.mod_index)
        self.carrier = blocks.add_const_ff(1.0)
        self.level = blocks.multiply_const_ff(TX_LEVEL)

        # ---- Sur-échantillonnage et passage en complexe --------------------
        self.resampler = filter.rational_resampler_fff(
            interpolation=interp, decimation=1, taps=[], fractional_bw=0)
        self.to_complex = blocks.float_to_complex(1)

        self.connect(audio_out, self.gain, self.clip, self.bpf,
                     self.mod, self.carrier, self.level,
                     self.resampler, self.to_complex)

        last = self.to_complex
        if a.duration > 0:
            self.head = blocks.head(gr.sizeof_gr_complex,
                                    int(round(a.duration * a.samp_rate)))
            self.connect(last, self.head)
            last = self.head

        # ---- Sortie : Pluto ou fichier -------------------------------------
        if a.output:
            self.sink = blocks.file_sink(gr.sizeof_gr_complex, a.output, False)
            self.sink.set_unbuffered(False)
        else:
            self.sink = self._make_pluto_sink(a)
        self.connect(last, self.sink)

    # ------------------------------------------------------------------------
    def _make_source(self, a):
        if a.source == "tone":
            self.src = analog.sig_source_f(AUDIO_RATE, analog.GR_COS_WAVE,
                                           a.tone_freq, 1.0, 0)
            return self.src

        if a.source == "mic":
            from gnuradio import audio
            self.src = audio.source(AUDIO_RATE, a.mic_device, True)
            return self.src

        # Fichier WAV : mélange stéréo -> mono et ré-échantillonnage à 48 kHz
        self.src = blocks.wavfile_source(a.wav, not a.no_loop)
        rate = int(self.src.sample_rate())
        chans = int(self.src.channels())
        print("WAV : %d Hz, %d canal(aux)" % (rate, chans), file=sys.stderr)
        out = self.src
        if chans >= 2:
            self.mix = blocks.add_ff(1)
            self.mix_gain = blocks.multiply_const_ff(0.5)
            self.connect((self.src, 0), (self.mix, 0))
            self.connect((self.src, 1), (self.mix, 1))
            self.connect(self.mix, self.mix_gain)
            out = self.mix_gain
        if rate != AUDIO_RATE:
            g = math.gcd(AUDIO_RATE, rate)
            self.wav_resampler = filter.rational_resampler_fff(
                interpolation=AUDIO_RATE // g, decimation=rate // g,
                taps=[], fractional_bw=0)
            self.connect(out, self.wav_resampler)
            out = self.wav_resampler
        return out

    def _make_pluto_sink(self, a):
        from gnuradio import iio
        uri = a.uri if a.uri else iio.get_pluto_uri()
        sink = iio.fmcomms2_sink_fc32(uri, [True, True], a.buffer_size, False)
        sink.set_len_tag_key("")
        sink.set_bandwidth(max(200000, a.samp_rate))
        sink.set_frequency(int(a.freq))
        sink.set_samplerate(a.samp_rate)
        sink.set_attenuation(0, a.atten)
        sink.set_filter_params("Auto", "", 0, 0)
        return sink


def main():
    parser = build_parser()
    a = parser.parse_args()
    check_args(parser, a)

    tb = AmTxPluto(a)

    def sig_handler(sig=None, frame=None):
        tb.stop()
        tb.wait()
        sys.exit(0)

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    dest = a.output if a.output else "Pluto"
    print("AM : %.6f MHz | source=%s | m=%.2f | bande %g-%g Hz | atténuation %.2f dB | %s"
          % (a.freq / 1e6, a.source, a.mod_index, a.low_cut, a.high_cut, a.atten, dest),
          file=sys.stderr)
    if a.duration <= 0:
        print("Émission en cours... Ctrl+C pour arrêter.", file=sys.stderr)

    tb.start()
    tb.wait()


if __name__ == "__main__":
    main()
