"""Synthesize a conversation soundtrack with the skill's toolkit."""

import argparse
import json
import math
from pathlib import Path

import numpy as np
from scipy.io import wavfile

import synth_audio as synth


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--plan', type=Path, required=True,
                    help='episode plan JSON produced by episode.py')
parser.add_argument('--out', type=Path, required=True,
                    help='output WAV path')
args = parser.parse_args()
brief = json.loads(args.plan.read_text(encoding='utf-8'))
sr = synth.SR
total = brief['duration']
t = synth.t_axis(total)
music = np.zeros((2, len(t)))
effects = np.zeros_like(music)


def stereo_place(bus, wave, when, gain, pan=0.0):
    synth.place(bus[0], wave, when, gain * np.sqrt(1 - pan))
    synth.place(bus[1], wave, when, gain * np.sqrt(1 + pan))


# Opt-in scoreCues: a deterministic woody muted-pluck lead (soft guitar-like,
# warm bass, recognizable pick attack/rest) replaces the looping chord bed so
# each episode can carry its own melodic line instead of the same pad every
# time. brief['scoreCues'] is a list of [seconds, noteName, duration, gain]
# (note e.g. 'D4'/'F#4'); the caller owns plan passthrough and note/timing
# validation and is expected to gate note durations to >= 0.02 s. Without it
# the legacy Am pad bed is rendered as before.
score_cues = brief.get('scoreCues')


def woody_pluck(freq, dur):
    """Deterministic soft guitar-like muted pluck: woody harmonic body, warm
    sub-octave bass, and a short fixed-seed pick attack. Reproducible run-to-run;
    degrades gracefully on very short durations (no samples -> silence, too
    short to filter -> unfiltered body)."""
    tt = synth.t_axis(dur)
    if len(tt) == 0:
        return np.zeros(0, dtype=np.float64)
    body = np.zeros_like(tt)
    # Guitar-ish harmonic stack; upper harmonics decay faster -> muted/woody.
    weights = (1.0, 0.45, 0.22, 0.10, 0.05)
    for n, w in enumerate(weights, start=1):
        body += w * np.sin(2 * np.pi * freq * n * tt) * np.exp(-tt * (4.2 + 0.9 * n))
    # Warm bass: sub-octave with a slower decay under the pluck.
    body += 0.35 * np.sin(2 * np.pi * freq * 0.5 * tt) * np.exp(-tt * 2.6)
    # scipy butter filters need more than their order*2 samples; skip the
    # lowpass on bodies too short to filter stably.
    if len(body) > 16:
        body = synth.lowpass(body, 1700)
    # Deterministic pick attack: brief band-limited click (fixed seed) placed
    # at the very start of the pluck, bounded to the body length.
    a_n = min(int(0.012 * sr), len(body))
    if a_n > 0:
        attack = np.arange(a_n, dtype=np.float64) / sr
        click = synth.bandpass(synth.noise(a_n, seed=1357), 1500, 4200)
        click = click * np.exp(-attack * 220) * np.minimum(1, attack / 0.0008)
        body[:a_n] = body[:a_n] * 0.6 + click * 0.25
    else:
        body = body * 0.6
    peak = max(np.max(np.abs(body)), 1e-6)
    return body / peak


def bass_clarinet(freq, dur):
    """A soft reed voice, led by odd harmonics and a slow breath onset."""
    time = synth.t_axis(dur)
    if len(time) <= 16:
        return np.zeros_like(time)
    phase = 2 * np.pi * freq * time + .08 * np.sin(2 * np.pi * 4.4 * time)
    reed = np.sin(phase) + .23 * np.sin(3 * phase) + .075 * np.sin(5 * phase)
    reed += .052 * np.sin(2 * phase)
    breath = synth.bandpass(synth.noise(len(time), seed=1707), 320, 1350)
    attack = (1 - np.exp(-time / .065)) ** 2
    release = np.clip((dur - time) / .29, 0, 1) ** 1.65
    body = synth.lowpass(reed + .055 * breath, 1460)
    return body * attack * release * np.exp(-time * .34)


if score_cues:
    voice = bass_clarinet if brief.get('scoreVoice') == 'bass-clarinet' else woody_pluck
    for idx, cue in enumerate(score_cues):
        when, note, dur, gain = cue
        tone = voice(synth.note_freq(note), float(dur))
        stereo_place(music, tone, float(when), float(gain),
                     0.15 if idx % 2 else -0.15)
else:
    chords = [
        ('A3', 'C4', 'E4'), ('F3', 'A3', 'E4'), ('C4', 'E4', 'G4'),
        ('G3', 'C4', 'D4'), ('A3', 'C4', 'E4'), ('F3', 'A3', 'C4'),
    ]
    starts = list(range(0, math.ceil(total), 6))
    for i, start in enumerate(starts):
        chord = chords[0] if i == len(starts) - 1 else chords[i % len(chords)]
        for idx, note in enumerate(chord):
            tone = synth.epiano(synth.note_freq(note), 5.4, index=.56)
            tone += .29 * synth.epiano(synth.note_freq(note) * 2, 5.4, index=.33)
            envelope = np.exp(-synth.t_axis(5.4) * .30)
            stereo_place(music, synth.lowpass(tone * envelope, 1600), start + idx * .5,
                         .068 if idx else .09, (idx - 1) * .26)

# New synchronized keyboard-tap mode: subtle phone-key taps on the exact fps
# onsets derived from the visible key-event schedule. Only these onsets are
# used (no legacy per-cue typing clicks), and any that fall inside the
# blue-dot (assistant thinking) intervals are dropped so those stays calm.
key_mode = 'keyClicks' in brief
blue = brief.get('blueDotIntervals') or []


def in_blue(when):
    return any(lo <= when < hi for lo, hi in blue)


if key_mode:
    prev_when = -10.0
    for idx, when in enumerate(brief['keyClicks']):
        if in_blue(when):
            continue
        # Soften dense clicks: gently attenuate taps that follow the previous
        # one too quickly (rapid pinyin runs), keeping them audible but subtle.
        gap = when - prev_when
        density_gain = 1.0 if gap > 0.12 else max(.45, gap / 0.12)
        prev_when = when
        # Deterministic slight pitch + gain variation per keystroke.
        jitter = (idx * 2654435761) & 0xffff
        pitch_mul = 1.0 + ((jitter % 91) - 45) / 1800.0  # ~+/-2.5%
        gain = .18 + ((jitter >> 8) % 41) / 1000.0       # .18..~.22
        dur = 0.030 + ((jitter >> 4) % 21) / 1000.0       # 30-50ms
        contact = synth.t_axis(dur)
        body = np.sin(2 * np.pi * 1180 * pitch_mul * contact)
        body += .35 * np.sin(2 * np.pi * 2240 * pitch_mul * contact)
        click = synth.bandpass(synth.noise(len(contact), seed=300 + idx), 700, 3200)
        tap = (body * .55 + click * .45) * np.exp(-contact * (90 + (jitter % 20)))
        tap *= np.minimum(1, contact / .0015)
        stereo_place(effects, tap, when, gain * density_gain,
                     .11 if idx % 2 else -.11)
else:
    for group in brief['typing']:
        for idx, when in enumerate(group):
            contact = synth.t_axis(.058)
            click = synth.bandpass(synth.noise(len(contact), seed=200 + idx), 400, 2400)
            click = (click * .34 + .37 * np.sin(2 * np.pi * 420 * contact)) * np.exp(-contact * 92)
            click *= np.minimum(1, contact / .002)
            stereo_place(effects, click, when, .24, .13 if idx % 2 else -.12)

# Send taps: in legacy mode a single thump per user send; in the new key mode
# every send (plus the hook send) gets a short low send tap at its visual
# onset, snapped to the 30fps grid. Normal sends sit on the left edge of a
# blue-dot interval; we keep that opening tap and let the interval stay calm
# afterwards (no typing clicks, no whoosh anticipation inside it).
fps = brief['fps']
send_times = list(brief['send'])
# Preserve the initial hook send tap only when the hook sound has not already
# been played for this episode (parent may mark hookAlreadySent when the hook
# audio is handled elsewhere, e.g. a reused intro).
if key_mode and 'hookUntil' in brief and not brief.get('hookAlreadySent'):
    send_times = [brief['hookUntil']] + send_times
for when in send_times:
    thump = synth.kick(dur=.19, f0=108, f1=90, decay=29)
    gain = .16
    if key_mode:
        # Snap to the first 30fps frame at/after the visual onset, matching the
        # key-click sampling. Subtler, lower send tap for the new soundtrack.
        when = math.ceil(when * fps) / fps
        thump = synth.kick(dur=.16, f0=92, f1=78, decay=34)
        gain = .12
    stereo_place(effects, thump, when, gain)

if not key_mode:
    for when in brief['replies']:
        cue = synth.lowpass(synth.whoosh(dur=.20), 1600)
        cue /= max(np.max(np.abs(cue)), 1e-6)
        stereo_place(effects, cue, when - .075, .069, -.09)
# In the new key mode the reply whoosh anticipation is skipped inside the
# blue-dot intervals; a faint centered whoosh marks each reply onset only when
# it is not inside a blue-dot interval, to avoid crowding the calm bed.
else:
    for when in brief['replies']:
        if in_blue(when):
            continue
        cue = synth.lowpass(synth.whoosh(dur=.18), 1400)
        cue /= max(np.max(np.abs(cue)), 1e-6)
        stereo_place(effects, cue, when, .04, 0.0)

# Lower reverb on the pluck lead (tighter, more intimate than the legacy pad).
_reverb_wet = .11 if score_cues else .18
music = synth.reverb_stereo(music, synth.make_ir(), wet=_reverb_wet)
duck = 1 - .64 * np.clip(1 - np.abs(t - (brief['lastSentence'] + .6)) / 3.1, 0, 1)

# In the new key mode, gently drop the music bed to near silence shortly after
# each send transient and hold it down through the blue-dot (assistant thinking)
# interval, so the calm spans stay clear of bed motion as well as clicks/whoosh.
if key_mode:
    music_gain = np.ones(len(t))
    for lo, hi in blue:
        # brief opening window around the send tap (~0.35s), then dip ~8x and
        # ease back up just before the reply begins.
        dip_start = lo + 0.35
        dip_end = hi
        seg = np.ones(len(t))
        before = t < lo
        seg[before] = 1.0
        open_win = (t >= lo) & (t < dip_start)
        seg[open_win] = 1.0
        dip_win = (t >= dip_start) & (t < dip_end)
        if score_cues:
            # Smoother cosine-shaped dip for the pluck lead so blue-dot calm
            # spans don't punch in/out; gentler floor than the legacy pad.
            phase = np.clip((t[dip_win] - dip_start) / max(1e-6, dip_end - dip_start), 0, 1)
            seg[dip_win] = 0.22 + 0.78 * (0.5 - 0.5 * np.cos(np.pi * phase))
        else:
            seg[dip_win] = 0.12 + 0.78 * np.clip((t[dip_win] - dip_start) / max(1e-6, dip_end - dip_start), 0, 1) ** 2
        seg[t >= dip_end] = 1.0
        music_gain = np.minimum(music_gain, seg)
    music = music * music_gain[None, :]

# Pluck lead sits a touch under the keystrokes/effects so the typing stays
# the foreground texture; legacy pad keeps its original 1.45 level.
_music_level = 1.25 if score_cues else 1.45
_peak_db = -6.3 if brief.get('scoreVoice') == 'bass-clarinet' else -1.6
fade = np.minimum(np.clip(t / .24, 0, 1), np.clip((total - t) / 1.75, 0, 1))
mix = synth.master(synth.highpass((music * _music_level * duck + effects) * fade, 55),
                   peak_db=_peak_db, drive=1.05)
assert mix.shape == (2, len(t))
args.out.parent.mkdir(parents=True, exist_ok=True)
wavfile.write(args.out, sr, np.ascontiguousarray(mix.T, dtype=np.float32))
print(f'{total:g} seconds · 48 kHz stereo')
