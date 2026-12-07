# Procedural Audio / SFX (NumPy DSP)

Pre-injected: `np`, `math`, `rng`, `SAMPLE_RATE` (44100), `DURATION`, `N`, `t` (seconds, length N), `lowpass(sig, hz)`, `bandpass(sig, lo, hi)`.
Assign a 1D float array of length `N` to `out_samples`. The host normalises, so the peak level does not matter, but the SHAPE does.

## 1. Envelopes: the #1 source of broken sounds
A one-shot is `attack → decay → (sustain) → release`. Write it as ONE piecewise envelope:
```python
a, r = 0.005, 0.25                                     # attack and release seconds
env = np.minimum(1.0, t / a) * np.exp(-np.maximum(t - a, 0.0) / r)
```
For a sustained sound (groan, engine, ambience) that fills the whole DURATION:
```python
env = np.minimum(1.0, t / 0.08) * np.minimum(1.0, (DURATION - t) / 0.15)   # fade in, hold, fade out
```
**Never** multiply several `np.clip(1 - np.exp(-(t - t0) / tau), 0, 1)` terms with different `t0`. Each one is 0 before its
`t0`, so the product is silent until the last `t0`. The host rejects sounds with long dead air.

## 2. Layering (3 bands make it sound "expensive")
1. **Transient (0–30 ms):** short noise burst, band-passed 1–6 kHz. Snap, click, crack.
2. **Body (20–200 ms):** pitched energy. A sine sweeping down (e.g. 180 → 45 Hz) for punch, or FM/saw for growls.
3. **Tail (0.2 s → end):** low-passed noise for rumble, reverb-like decays, or a sustained texture.
Sum the layers with different envelopes, then `out_samples = np.tanh(1.5 * mix)` for warm saturation.

## 3. Recipes
| Sound | Recipe |
|---|---|
| Pistol shot | noise burst bp 1.5–7 kHz (10 ms) + sine 160→50 Hz (80 ms) + lp 900 Hz noise tail (250 ms) |
| Shotgun | like pistol but body 120→35 Hz, tail 600 ms, more low end, tanh drive 2.5 |
| Suppressed shot | no crack: bp 300–2 kHz noise (40 ms) + mechanical click (bp 3–6 kHz, 5 ms) 30 ms later |
| Reload click | two clicks: bp 2–5 kHz noise bursts 3–6 ms long, 60–120 ms apart, second one louder |
| Mag out / in | low thud (sine 120 Hz, 40 ms) + metallic ring (sines 2.1, 3.4, 5.2 kHz, 60 ms decay) |
| Zombie groan | saw-ish (sum of 1/n harmonics) at 70–110 Hz with slow pitch wobble (2–4 Hz, ±8%), formant band-pass 300–900 Hz, breath noise bp 400–1500 Hz |
| Footstep | lp 400 Hz thump (30 ms) + bp 2–6 kHz grit (20 ms); vary pitch ±5% per step |
| Explosion | sub sine 60→25 Hz (500 ms) + lp 1.2 kHz noise with exp decay 1.5 s + crackle (sparse random clicks) |
| UI click | sine 1.8 kHz, 15 ms decay, plus 1 short noise tick |
| Pickup chime | 2–3 sines in a major arpeggio (e.g. 880, 1108, 1318 Hz), 40 ms apart, 300 ms decay |

## 4. Loops (`seamless_loop`)
- The loop must end where it starts: use whole cycles (frequencies that are multiples of 1/DURATION) and envelopes that are constant (no fade) over the loop.
- Ambience: several low-passed noise layers with slow periodic (whole-cycle) amplitude modulation.

## 5. Checks
- The sound starts within 10 ms (except deliberate pre-delay) and has no silent gap in the middle.
- No DC offset: subtract `out_samples.mean()`. No NaN (avoid dividing by `t` at t = 0).

## 6. Event-Synced Weapon & Animation Sounds (`attach_sound`)
- `anim_tools.attach_sound` pairs generated WAV clips with animated GLB clips in `<stem>_anim_events.json` (each event has `time` in seconds, `sound` relative filename, `gain`, and `pitch_jitter`).
- Durations should match the physical action (`_sound_length`):
  - **Dry-fire / hammer click**: `~0.25s`
  - **Slide rack / bolt slam / magazine insert**: `~0.40s`
  - **Equip / draw / foley**: `~0.50s`
  - **Gunshot / heavy pistol (.50 AE) / cannon**: `~0.9–1.2s`
- Sound prompts should NOT trigger `online_reference` lookups (`fetch_reference` is gated to 3D/model prompts, not audio).
- Verified end-to-end on Desert Eagle `.50 AE` (`20261206_210943_desert_eagle_ae_pistol_5108`) and in DEADLINE (`[9] .50AE`): `fire` (t=0.0), `reload` (mag at 0.45s, slide at 1.296s), `reload_empty` (mag at 0.55s, slide at 1.584s), `dry_fire` (t=0.0), `equip` (t=0.0).
