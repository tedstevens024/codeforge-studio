"""#16 Pure-Code Procedural Game Audio SFX & Footstep Synthesizer (NumPy + SciPy + stdlib wave).

Synthesizes 44.1kHz 16-bit PCM .wav sound effects + waveform preview PNG directly from prompts.
"""

from __future__ import annotations

import hashlib
import math
import re
import wave
from pathlib import Path
from typing import Any, Dict

import numpy as np
from PIL import Image, ImageDraw
from scipy.signal import butter, lfilter

from .sandbox import execute_sandboxed

SAMPLE_RATE = 44100


def _make_seamless_loop(sig: np.ndarray, fade_sec: float = 0.08) -> np.ndarray:
    """Apply equal-power crossfade between tail and head so the WAV loops with zero click."""
    fade_n = min(len(sig) // 4, max(64, int(SAMPLE_RATE * fade_sec)))
    if fade_n < 32 or len(sig) <= fade_n * 2:
        return sig
    theta = np.linspace(0.0, 0.5 * np.pi, fade_n, dtype=np.float64)
    head = sig[:fade_n] * np.sin(theta) + sig[-fade_n:] * np.cos(theta)
    out = sig[:-fade_n].copy()
    out[:fade_n] = head
    return out


def adsr_envelope(n: int, attack: float = 0.01, decay: float = 0.08, sustain: float = 0.7, release: float = 0.12) -> np.ndarray:
    """Generate a smooth ADSR amplitude envelope of length `n`."""
    env = np.full(n, float(sustain), dtype=np.float64)
    na = max(1, min(n, int(SAMPLE_RATE * attack)))
    nd = max(1, min(n - na, int(SAMPLE_RATE * decay)))
    nr = max(1, min(n, int(SAMPLE_RATE * release)))
    env[:na] = np.linspace(0.0, 1.0, na)
    if nd > 0 and na < n:
        env[na : na + nd] = np.linspace(1.0, float(sustain), nd)
    if nr > 0:
        env[-nr:] *= np.linspace(1.0, 0.0, nr)
    return env


def apply_stereo_reverb_delay(mono: np.ndarray, wet: float = 0.22) -> np.ndarray:
    """Create rich true-stereo (N, 2) output using asymmetric stereo tap delays + gentle reverb."""
    n = len(mono)
    left = mono.copy()
    right = mono.copy()
    # Asymmetric early reflections + Schroeder stereo width taps (deterministic!)
    for d_ms, gain in ((19, 0.32), (43, 0.20), (79, 0.12)):
        d = int(SAMPLE_RATE * d_ms / 1000.0)
        if 0 < d < n:
            left[d:] += mono[:-d] * (gain * wet)
    for d_ms, gain in ((27, 0.32), (53, 0.20), (91, 0.12)):
        d = int(SAMPLE_RATE * d_ms / 1000.0)
        if 0 < d < n:
            right[d:] += mono[:-d] * (gain * wet)
    return np.stack([left, right], axis=-1)


def _save_wav_and_waveform(sig: np.ndarray, out_dir: Path, slug: str, kind: str, dur: float, seamless_loop: bool = False, stereo: bool = True) -> Dict[str, Any]:
    arr = np.asarray(sig, dtype=np.float64)
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    if arr.ndim == 2 and arr.shape[-1] == 2:
        stereo_sig = arr
        if seamless_loop:
            stereo_sig = np.stack([_make_seamless_loop(stereo_sig[:, 0]), _make_seamless_loop(stereo_sig[:, 1])], axis=-1)
    else:
        mono = arr.reshape(-1)
        if seamless_loop:
            mono = _make_seamless_loop(mono)
        stereo_sig = apply_stereo_reverb_delay(mono, wet=0.26 if seamless_loop else 0.18) if stereo else mono[:, None]

    peak = float(np.max(np.abs(stereo_sig))) + 1e-8
    stereo_sig = np.tanh((stereo_sig / peak) * 1.25) * 0.88
    if not seamless_loop:
        # One-shots: cut the trailing silence (keep a short natural tail) so game sounds trigger tight.
        level = np.abs(stereo_sig).max(axis=-1)
        loud = np.nonzero(level > 0.88 * 10 ** (-48 / 20))[0]
        if len(loud):
            end = min(len(level), int(loud[-1]) + int(0.05 * SAMPLE_RATE))
            if end < len(level) - int(0.03 * SAMPLE_RATE):
                stereo_sig = stereo_sig[:end].copy()
                fade = min(len(stereo_sig), int(0.03 * SAMPLE_RATE))
                stereo_sig[-fade:] *= np.linspace(1.0, 0.0, fade)[:, None]
    pcm = np.clip(stereo_sig * 32767.0, -32768, 32767).astype("<i2")
    channels = int(pcm.shape[-1])

    wav_path = out_dir / f"{slug}.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())

    mono_vis = stereo_sig.mean(axis=-1)
    wave_png = _render_waveform_png(mono_vis, out_dir / f"{slug}_waveform.png")
    meta = {
        "kind": kind,
        "duration": round(len(pcm) / SAMPLE_RATE, 3),
        "sample_rate": SAMPLE_RATE,
        "channels": channels,
        "loop": seamless_loop,
        "wav_file": wav_path.name,
    }
    meta_path = out_dir / f"{slug}_audio.json"
    import json
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return {
        "kind": kind,
        "duration": meta["duration"],
        "sample_rate": SAMPLE_RATE,
        "channels": channels,
        "loop": seamless_loop,
        "files": {"audio": wav_path.name, "waveform": wave_png.name, "audio_meta": meta_path.name},
        "preview_name": wave_png.name,
    }


def _lowpass(sig: np.ndarray, cutoff: float, order: int = 3) -> np.ndarray:
    nyq = 0.5 * SAMPLE_RATE
    b, a = butter(order, min(0.99, max(0.002, cutoff / nyq)), btype="low")
    return lfilter(b, a, sig)


def _bandpass(sig: np.ndarray, lo: float, hi: float, order: int = 2) -> np.ndarray:
    nyq = 0.5 * SAMPLE_RATE
    b, a = butter(order, [max(0.002, lo / nyq), min(0.99, hi / nyq)], btype="band")
    return lfilter(b, a, sig)


def _render_waveform_png(samples: np.ndarray, path: Path, width: int = 512, height: int = 220) -> Path:
    img = Image.new("RGBA", (width, height), (16, 20, 28, 255))
    d = ImageDraw.Draw(img)
    mid = height // 2
    d.line([(0, mid), (width, mid)], fill=(42, 54, 72, 255), width=1)

    step = max(1, len(samples) // width)
    for x in range(width):
        seg = samples[x * step : (x + 1) * step]
        if len(seg) == 0:
            break
        peak = float(np.max(np.abs(seg)))
        bar = int(peak * (height * 0.44))
        d.line([(x, mid - bar), (x, mid + bar)], fill=(56, 189, 248, 255), width=1)

    img.save(path)
    return path



def _hit(text: str, words) -> bool:
    """True when any keyword appears as a whole word (plural/-ing/-ed forms allowed): "hum" does not match "human"."""
    return any(re.search(rf"(?<![a-z]){re.escape(w)}(?:s|es|ing|ed|er)?(?![a-z])", text) for w in words)


def _extra_sfx(text: str, t: np.ndarray, dur: float, noise: np.ndarray, rng: np.random.Generator):
    """Common 2D/arcade/UI game sounds. Returns (kind, signal) or None."""
    sr = SAMPLE_RATE

    def tone(freq, shape="sine"):
        ph = 2 * np.pi * np.cumsum(np.broadcast_to(freq, t.shape)) / sr
        if shape == "square":
            return np.sign(np.sin(ph)) * 0.6
        if shape == "tri":
            return 2 / np.pi * np.arcsin(np.sin(ph))
        return np.sin(ph)

    if _hit(text, ("ui", "button", "menu", "hover", "interface", "select", "confirm", "cancel")):
        if _hit(text, ("cancel", "back", "error", "deny")):
            f = np.where(t < 0.06, 520.0, 380.0)
            return "ui_cancel", tone(f, "tri") * np.exp(-t * 18.0) * (t < 0.16)
        if _hit(text, ("confirm", "select", "accept", "ok")):
            f = np.where(t < 0.05, 880.0, 1320.0)
            return "ui_confirm", tone(f, "tri") * np.exp(-t * 14.0) * (t < 0.2)
        return "ui_click", tone(1400.0) * np.exp(-t * 60.0) + _bandpass(noise, 2500, 7000) * np.exp(-t * 120.0) * 0.35
    if _hit(text, ("jump", "hop", "bounce")):
        f = 220 + 700 * np.clip(t / 0.18, 0, 1) ** 0.7
        return "jump", tone(f, "square") * np.exp(-t * 9.0) * (t < 0.3)
    if _hit(text, ("hurt", "damage", "ouch", "player hit", "take hit")):
        f = 520 * np.exp(-t * 7.0) + 90
        return "hurt", (tone(f, "square") * 0.7 + _bandpass(noise, 300, 3000) * 0.4) * np.exp(-t * 10.0)
    if _hit(text, ("level up", "levelup", "power up", "powerup", "upgrade", "achievement", "victory", "win")):
        notes = [523.25, 659.25, 783.99, 1046.5]
        step = min(0.09, dur / 6)
        idx = np.clip((t / step).astype(int), 0, len(notes) - 1)
        f = np.array(notes)[idx]
        return "power_up", (tone(f, "square") * 0.5 + tone(f * 2, "tri") * 0.3) * np.exp(-np.maximum(t - step * 4, 0) * 6.0)
    if _hit(text, ("game over", "lose", "fail", "defeat")):
        notes = [392.0, 349.23, 311.13, 261.63]
        step = min(0.22, dur / 5)
        idx = np.clip((t / step).astype(int), 0, len(notes) - 1)
        f = np.array(notes)[idx] * (1 + 0.006 * np.sin(2 * np.pi * 6 * t))
        return "game_over", tone(f, "tri") * np.exp(-np.maximum(t - step * 3, 0) * 3.0)
    if _hit(text, ("coin", "collect", "gem", "rupee", "point")):
        f = np.where(t < 0.07, 988.0, 1319.0)
        return "coin", tone(f, "square") * 0.6 * np.exp(-np.maximum(t - 0.07, 0) * 10.0) * (t < 0.5)
    if _hit(text, ("magic", "spell", "cast", "enchant", "heal", "teleport", "portal", "sparkle")):
        shimmer = sum(tone(1200 * k + 40 * np.sin(2 * np.pi * (3 + k) * t)) * (0.5 / k) for k in (1, 1.5, 2, 3))
        sweep = tone(300 + 900 * t / dur, "sine") * 0.4
        env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 0.7
        return "magic_spell", (shimmer * 0.5 + sweep + _bandpass(noise, 4000, 9000) * 0.15) * env
    if _hit(text, ("splash", "water", "drip", "bubble")):
        if _hit(text, ("drip", "bubble")):
            f = 600 + 1400 * np.clip(t / 0.05, 0, 1)
            return "water_drip", tone(f) * np.exp(-t * 40.0)
        return "water_splash", _bandpass(noise, 300, 5000) * np.exp(-t * 6.0) * (1 - np.exp(-t * 80)) + _lowpass(noise, 400) * np.exp(-t * 9) * 0.6
    if _hit(text, ("punch", "kick", "slap", "smack", "melee hit")):
        return "punch", _lowpass(noise, 1200) * np.exp(-t * 35.0) * 1.4 + tone(110 * np.exp(-t * 15) + 50) * np.exp(-t * 20.0)
    if _hit(text, ("arrow", "bow", "throw")):
        env = np.exp(-((t - 0.12) / 0.08) ** 2)
        return "arrow_whoosh", _bandpass(noise, 800, 4000) * env + (tone(140) * np.exp(-np.maximum(t - 0.22, 0) * 30) * (t > 0.22)) * 0.8
    if _hit(text, ("scream", "yell", "shout", "shriek", "screech") ) and not _hit(text, ("tire", "brake")):
        f = (520 + 160 * np.sin(2 * np.pi * 5.5 * t)) * (1 + 0.25 * np.clip(t / dur, 0, 1))
        voice = sum(tone(f * k) * (0.7 / k) for k in (1, 2, 3, 4))
        breath = _bandpass(noise, 1500, 5000) * 0.35
        env = np.clip(t / 0.05, 0, 1) * np.exp(-np.maximum(t - dur * 0.6, 0) * 6.0)
        return "scream", (voice * 0.5 + breath) * env
    if _hit(text, ("door", "creak", "hinge")):
        f = 180 + 90 * np.sin(2 * np.pi * 1.3 * t) + 20 * rng.standard_normal(len(t)).cumsum() / np.sqrt(len(t))
        grit = np.sign(np.sin(2 * np.pi * np.cumsum(f / 6) / sr)) * 0.3
        return "door_creak", (tone(f, "tri") * 0.5 + grit) * np.sin(np.pi * np.clip(t / dur, 0, 1))
    return None


def generate_sfx_wav(
    prompt: str,
    out_dir: Path,
    duration: float = 0.8,
    seed: int | None = None,
    seamless_loop: bool = False,
) -> Dict[str, Any]:
    """Synthesize a procedural game SFX, ambient bed, or PS2/PS3 music loop .wav + waveform PNG."""
    out_dir.mkdir(parents=True, exist_ok=True)
    text = prompt.lower().strip()
    if seed is None:
        seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:4], "big") & 0x7FFFFFFF
    rng = np.random.default_rng(seed)

    is_music_or_amb = _hit(text, (
        "music", "loop", "beat", "synthwave", "ambient", "ambience", "drone",
        "rain", "storm", "wind", "bunker", "hum", "campfire", "crackle", "theme",
    ))
    if is_music_or_amb and duration <= 1.0:
        duration = 4.0
        seamless_loop = True
    if "loop" in text or "ambient" in text or "music" in text:
        seamless_loop = True

    dur = max(0.15, min(16.0, float(duration)))
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    noise = rng.standard_normal(n)

    extra = None if _hit(text, ("music", "theme", "ambient", "ambience", "loop")) else _extra_sfx(text, t, dur, noise, rng)
    if extra is not None:
        kind, sig = extra
    elif _hit(text, ("combat music", "battle music", "boss music", "action music", "drum beat")):
        kind = "combat_music"
        bpm = 128.0
        spb = 60.0 / bpm
        beat_pos = (t % spb) / spb
        sub_pos = (t % (spb * 0.25)) / (spb * 0.25)
        bar_idx = np.floor(t / (spb * 4.0)).astype(int)
        step_idx = np.floor(t / (spb * 0.25)).astype(int) % 16
        # Kick on every beat + Snare on beats 2 & 4 + 16th hi-hat
        kick = np.sin(2 * np.pi * (135 * np.exp(-beat_pos * 18) + 42) * (t % spb)) * np.exp(-beat_pos * 7.5)
        is_snare = ((np.floor(t / spb).astype(int) % 2) == 1).astype(np.float64)
        snare = is_snare * (_bandpass(noise, 700, 5200) * np.exp(-beat_pos * 12.0) * 0.85)
        hat = _bandpass(noise, 5500, 11000) * np.exp(-sub_pos * 18.0) * 0.22
        # Gritty PS2 minor sawtooth bassline (E1, E1, G1, A1, Bb1, A1, G1, E1)
        notes = np.array([41.20, 41.20, 49.00, 55.00, 58.27, 55.00, 49.00, 41.20])
        f_bass = notes[(step_idx // 2) % 8] * np.where(bar_idx % 2 == 1, 1.1892, 1.0)
        ph = 2 * np.pi * np.cumsum(f_bass) / SAMPLE_RATE
        bass = _lowpass(np.tanh(2.4 * (np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.33 * np.sin(3 * ph))), 520) * (0.4 + 0.6 * np.exp(-sub_pos * 3.0))
        # Dark Arp Lead
        arp_notes = np.array([164.81, 196.00, 246.94, 293.66, 329.63, 293.66, 246.94, 196.00])
        f_arp = arp_notes[step_idx % 8]
        ph_a = 2 * np.pi * np.cumsum(f_arp) / SAMPLE_RATE
        lead = np.sin(ph_a + 0.6 * np.sin(2 * ph_a)) * np.exp(-sub_pos * 5.5) * 0.28
        sig = kick * 1.05 + snare + hat + bass * 0.85 + lead
    elif _hit(text, ("synthwave", "retro music", "arcade music", "menu theme", "music")):
        kind = "synthwave_music"
        bpm = 116.0
        spb = 60.0 / bpm
        beat_pos = (t % spb) / spb
        sub_pos = (t % (spb * 0.5)) / (spb * 0.5)
        step8 = np.floor(t / (spb * 0.5)).astype(int)
        kick = np.sin(2 * np.pi * (125 * np.exp(-beat_pos * 16) + 45) * (t % spb)) * np.exp(-beat_pos * 8.0)
        snare = ((np.floor(t / spb).astype(int) % 2) == 1) * (_bandpass(noise, 600, 4800) * np.exp(-beat_pos * 10.0) * 0.7)
        prog = np.array([55.0, 55.0, 43.65, 43.65, 32.70, 32.70, 36.71, 41.20])
        f_root = prog[(step8 // 4) % 8]
        ph_b = 2 * np.pi * np.cumsum(f_root * np.where(step8 % 2 == 1, 2.0, 1.0)) / SAMPLE_RATE
        bass = _lowpass(np.tanh(2.0 * (np.sin(ph_b) + 0.6 * np.sin(2 * ph_b))), 650) * np.exp(-sub_pos * 2.8) * 0.85
        arp_mult = np.array([4.0, 4.7568, 6.0, 8.0])[step8 % 4]
        ph_l = 2 * np.pi * np.cumsum(f_root * arp_mult) / SAMPLE_RATE
        arp = (np.sin(ph_l) + 0.4 * np.sin(ph_l * 1.005)) * np.exp(-sub_pos * 4.2) * 0.32
        sig = kick + snare + bass + arp
    elif _hit(text, ("horror", "drone", "eerie", "suspense", "dark ambient")):
        kind = "horror_drone"
        lfo = 0.5 + 0.5 * np.sin(2 * np.pi * 0.22 * t)
        sub = np.sin(2 * np.pi * 36.71 * t) + 0.6 * np.sin(2 * np.pi * 54.5 * t + 0.8 * np.sin(2 * np.pi * 0.13 * t))
        metallic = np.sin(2 * np.pi * 418 * t + 2.4 * np.sin(2 * np.pi * 293 * t) * lfo) * 0.22
        breath = _bandpass(noise, 180, 950) * (0.25 + 0.35 * lfo)
        sig = np.tanh(sub * 0.8 + metallic + breath)
    elif _hit(text, ("rain", "storm", "weather", "downpour")):
        kind = "rain_ambient"
        wash = _bandpass(noise, 700, 5800) * 0.55
        drops_env = (rng.random(n) > 0.9985).astype(np.float64)
        drops = _bandpass(lfilter([1.0], [1.0, -0.92], drops_env * rng.standard_normal(n)), 1800, 7500) * 0.45
        rumble = _lowpass(noise, 140) * (0.35 + 0.25 * np.sin(2 * np.pi * 0.18 * t))
        sig = wash + drops + rumble
    elif _hit(text, ("wind", "blizzard", "howl", "cave")):
        kind = "wind_ambient"
        sweep = 0.5 + 0.5 * np.sin(2 * np.pi * 0.28 * t)
        w1 = _bandpass(noise, 260, 780) * (0.4 + 0.6 * sweep)
        w2 = _bandpass(noise, 520, 1450) * (0.7 - 0.5 * sweep) * 0.55
        sig = w1 + w2
    elif _hit(text, ("bunker", "hum", "generator", "fluorescent", "room tone")):
        kind = "bunker_hum"
        hum = 0.55 * np.sin(2 * np.pi * 60 * t) + 0.32 * np.sin(2 * np.pi * 120 * t) + 0.18 * np.sin(2 * np.pi * 180 * t)
        vent = _lowpass(noise, 380) * 0.35 + _bandpass(noise, 1200, 3400) * 0.06
        sig = hum * (0.88 + 0.12 * np.sin(2 * np.pi * 0.6 * t)) + vent
    elif _hit(text, ("campfire", "crackle", "torch", "burning")):
        kind = "fire_crackle"
        roar = _lowpass(noise, 260) * 0.65
        pops = (rng.random(n) > 0.9991).astype(np.float64) * rng.uniform(0.5, 1.5, n)
        crackle = _bandpass(lfilter([1.0], [1.0, -0.85], pops), 1400, 6800) * 0.9
        sig = roar + crackle
    elif _hit(text, ("car", "engine", "motor", "rev", "drive", "truck", "vehicle", "idle")):
        kind = "car_engine"
        # Deep combustion pulse train + RPM rev sweep + exhaust rumble
        rpm = 28.0 + 48.0 * (0.5 - 0.5 * np.cos(2 * np.pi * t / dur))
        if "rev" in text or "accel" in text or "drift" in text:
            rpm = 26.0 + 95.0 * (t / dur) ** 1.3 * np.exp(-np.maximum(0.0, t - dur * 0.75) * 4.0)
        phase = 2 * np.pi * np.cumsum(rpm) / SAMPLE_RATE
        cyl = np.tanh(3.2 * (np.sin(phase) + 0.6 * np.sin(2 * phase) + 0.35 * np.sin(3 * phase) + 0.2 * np.sin(4 * phase)))
        exhaust = _lowpass(cyl + 0.25 * noise, 420.0)
        whine = _bandpass(np.sin(phase * 3.0) + 0.2 * noise, 600.0, 2200.0) * 0.18
        env = np.minimum(1.0, t / 0.04) * np.minimum(1.0, (dur - t) / 0.06)
        sig = (exhaust * 1.15 + whine) * env
    elif _hit(text, ("tire", "screech", "skid", "drift", "brake")):
        kind = "tire_screech"
        f_skid = 1350.0 + 260.0 * np.sin(2 * np.pi * 6.5 * t) + 120.0 * np.sin(2 * np.pi * 17.0 * t)
        squeal = np.sin(2 * np.pi * np.cumsum(f_skid) / SAMPLE_RATE)
        squeal += 0.45 * np.sin(2 * np.pi * np.cumsum(f_skid * 1.48) / SAMPLE_RATE)
        grit = _bandpass(noise, 1100.0, 4200.0) * 0.45
        env = np.sin(np.pi * np.clip(t / dur, 0.0, 1.0)) ** 0.5
        sig = (squeal * 0.7 + grit) * env
    elif _hit(text, ("crash", "smash", "impact", "wreck", "shatter")):
        kind = "metal_crash"
        clang = (
            np.sin(2 * np.pi * 310 * t) * 0.5
            + np.sin(2 * np.pi * 587 * t) * 0.4
            + np.sin(2 * np.pi * 1140 * t) * 0.3
        ) * np.exp(-t * 8.5)
        crunch = _bandpass(noise, 250.0, 5200.0) * np.exp(-t * 5.2)
        thud = np.sin(2 * np.pi * (95 * np.exp(-t * 10) + 28) * t) * np.exp(-t * 7.0)
        sig = clang + crunch * 1.2 + thud * 0.9
    elif _hit(text, ("shotgun", "cannon", "blast", "magnum", "50 ae", ".50")):
        kind = "shotgun_blast"
        sub = np.sin(2 * np.pi * (95 * np.exp(-t * 11) + 32) * t) * np.exp(-t * 5.5)
        boom = np.sin(2 * np.pi * (160 * np.exp(-t * 16) + 42) * t) * np.exp(-t * 8.5)
        body = _lowpass(noise, 340) * np.exp(-t * 6.5) * 0.95
        crack = _bandpass(noise, 700, 4200) * np.exp(-t * 16.0)
        tail = _lowpass(noise, 750) * np.exp(-t * 3.8) * 0.55
        sig = np.tanh(1.6 * (sub * 1.15 + boom * 0.85 + body + crack * 0.95 + tail))
    elif _hit(text, ("reload", "click", "cock", "latch")):
        kind = "reload_click"
        env = np.exp(-((t - 0.05) / 0.015) ** 2) + 0.85 * np.exp(-((t - 0.22) / 0.018) ** 2)
        sig = _bandpass(noise, 1400, 7500) * env + np.sin(2 * np.pi * 1800 * t) * env * 0.35
    elif _hit(text, ("gun", "pistol", "rifle", "shoot", "shot", "fire")):
        kind = "gunshot"
        sub = np.sin(2 * np.pi * (110 * np.exp(-t * 16) + 38) * t) * np.exp(-t * 9.0)
        punch = np.sin(2 * np.pi * (220 * np.exp(-t * 24) + 55) * t) * np.exp(-t * 18.0)
        body = _lowpass(noise, 420) * np.exp(-t * 10.0) * 0.8
        snap = _bandpass(noise, 700, 5200) * np.exp(-t * 22.0)
        tail = _lowpass(noise, 850) * np.exp(-t * 5.0) * 0.35
        sig = np.tanh(1.5 * (sub * 0.95 + punch * 0.85 + body + snap * 1.0 + tail))
    elif _hit(text, ("explosion", "boom", "grenade", "bomb")):
        kind = "explosion"
        rumble = _lowpass(noise, 320) * np.exp(-t * 2.2)
        crack = _lowpass(noise, 3200) * np.exp(-t * 9.0) * 0.7
        sub = np.sin(2 * np.pi * (85 * np.exp(-t * 5) + 24) * t) * np.exp(-t * 3.0)
        sig = rumble * 1.3 + crack + sub * 0.9
    elif _hit(text, ("zombie", "groan", "growl", "monster", "roar")):
        kind = "zombie_groan"
        f0 = 78.0 + 18.0 * np.sin(2 * np.pi * 3.2 * t) - 22.0 * (t / dur)
        phase = 2 * np.pi * np.cumsum(f0) / SAMPLE_RATE
        # Sawtooth-like vocal cord wave + formant bandpass
        vocal = np.tanh(2.5 * (np.sin(phase) + 0.5 * np.sin(2 * phase) + 0.33 * np.sin(3 * phase)))
        rasp = _bandpass(vocal + 0.35 * noise, 220, 1100)
        env = np.sin(np.pi * (t / dur)) ** 0.7
        sig = rasp * env
    elif _hit(text, ("footstep", "step", "walk", "boot")):
        kind = "footstep"
        thud = np.sin(2 * np.pi * (120 * np.exp(-t * 30) + 40) * t) * np.exp(-t * 24.0)
        gravel = _bandpass(noise, 400, 3200) * np.exp(-t * 30.0) * 0.75
        sig = thud + gravel
    elif _hit(text, ("sword", "slash", "whoosh", "swing", "axe")):
        kind = "sword_slash"
        env = np.exp(-((t - dur * 0.35) / (dur * 0.18)) ** 2)
        whoosh = _bandpass(noise, 300, 2600) * env
        ring = np.sin(2 * np.pi * (1650 - 500 * t / dur) * t) * env * 0.25
        sig = whoosh * 1.2 + ring
    elif _hit(text, ("laser", "plasma", "scifi", "zap")):
        kind = "laser"
        freq = 1900 * np.exp(-t * 9.0) + 180
        sig = np.sin(2 * np.pi * np.cumsum(freq) / SAMPLE_RATE) * np.exp(-t * 6.5)
    elif _hit(text, ("pickup", "coin", "chime", "powerup", "heal")):
        kind = "pickup_chime"
        f = np.where(t < dur * 0.35, 660.0, 990.0)
        sig = (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t)) * np.exp(-t * 5.0)
    elif _hit(text, ("ui", "button", "menu", "beep", "hover")):
        kind = "ui_click"
        sig = np.sin(2 * np.pi * 1100 * t) * np.exp(-t * 45.0) + _bandpass(noise, 2000, 6000) * np.exp(-t * 80.0) * 0.4
    else:
        kind = "hit_impact"
        sig = np.sin(2 * np.pi * (160 * np.exp(-t * 22) + 45) * t) * np.exp(-t * 16.0) + _lowpass(noise, 1800) * np.exp(-t * 20.0)

    slug = re.sub(r"[^a-z0-9]+", "_", text).strip("_")[:36] or kind
    return _save_wav_and_waveform(sig, out_dir, slug, kind, dur, seamless_loop=seamless_loop)


_ONE_SHOT_WORDS = ("shot", "blast", "click", "gunshot", "impact", "hit", "pickup", "chime", "ui", "slash", "footstep", "pop",
                   "jump", "punch", "kick", "reload", "coin", "menu", "button", "confirm", "cancel", "hurt", "drip", "arrow", "beep")


def check_audio_quality(arr: np.ndarray, prompt: str = "") -> None:
    """Reject AI audio that runs without errors but is broken (NaN, silent, or mostly dead air).

    Raising here makes the AI retry loop send the reason back to the model.
    """
    if not np.all(np.isfinite(arr)):
        raise ValueError("Audio quality check failed: `out_samples` contains NaN/inf values.")
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak < 1e-4:
        raise ValueError("Audio quality check failed: the sound is completely silent. Check your envelope math "
                         "(np.clip of a negative exp(-(t - t0)/tau) term is 0 before t0).")
    norm = arr / peak
    chunks = np.array_split(norm, 20)
    rms = np.array([float(np.sqrt(np.mean(c * c))) for c in chunks])
    dead = rms < 0.01
    # Sustained sounds (groans, ambience, engines, music) must not have long dead stretches.
    one_shot = any(w in prompt.lower() for w in _ONE_SHOT_WORDS)
    if not one_shot and dead[:-2].mean() > 0.35:
        raise ValueError(
            f"Audio quality check failed: {int(dead.mean() * 100)}% of the sound is near-silent "
            "(dead air in the middle). Make the envelope sustain across the whole DURATION; "
            "multiplying several envelopes that start at different times usually causes this."
        )
    if dead[0] and dead[1] and dead[2]:
        raise ValueError("Audio quality check failed: the first 15% of the sound is silent; start the sound immediately.")


def execute_custom_audio_code(
    code: str,
    out_dir: Path,
    prompt: str,
    duration: float = 1.2,
    seed: int = 42,
    seamless_loop: bool = False,
) -> Dict[str, Any]:
    """Execute AI-generated NumPy/SciPy DSP synthesis code inside the AST security sandbox."""
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = max(0.15, min(16.0, float(duration)))
    n = int(SAMPLE_RATE * dur)
    rng = np.random.default_rng(seed)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    env: Dict[str, Any] = {
        "np": np,
        "math": math,
        "rng": rng,
        "SAMPLE_RATE": SAMPLE_RATE,
        "DURATION": dur,
        "N": n,
        "t": t,
        "lowpass": _lowpass,
        "bandpass": _bandpass,
        "butter": butter,
        "lfilter": lfilter,
        "out_samples": None,
    }
    env = execute_sandboxed(code, env)
    sig = env.get("out_samples")
    if sig is None:
        sig = env.get("sig")
    if sig is None:
        raise ValueError("AI audio DSP script must assign a 1D NumPy float array to `out_samples`.")
    arr = np.asarray(sig, dtype=np.float64)
    if arr.ndim == 2:
        arr = arr.mean(axis=-1 if arr.shape[-1] <= 2 else 0)
    if arr.size < 64:
        raise ValueError(f"`out_samples` is too short ({arr.size} samples).")
    check_audio_quality(arr, prompt)
    slug =re.sub(r"[^a-z0-9]+", "_", prompt.lower()).strip("_")[:36] or "ai_audio"
    return _save_wav_and_waveform(arr, out_dir, slug, "ai_custom_dsp", dur, seamless_loop=seamless_loop)
