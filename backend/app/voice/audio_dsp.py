"""Clean DSP audio processing: resampling, subtle warm EQ, loudness normalization, and stitching."""

import io
from typing import Sequence

import numpy as np
from scipy import signal
import soundfile as sf

TARGET_SAMPLE_RATE = 24000
TARGET_RMS_DBFS = -18.5
PEAK_LIMIT_LINEAR = 0.89  # ~ -1.0 dBFS headroom


def _to_mono_float32(samples: np.ndarray) -> np.ndarray:
    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim == 2:
        arr = np.mean(arr, axis=1)
    return arr.astype(np.float32)


def _resample_if_needed(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or len(samples) == 0:
        return samples
    gcd = int(np.gcd(src_sr, dst_sr))
    up = dst_sr // gcd
    down = src_sr // gcd
    resampled = signal.resample_poly(samples, up, down)
    return resampled.astype(np.float32)


def _trim_silence(samples: np.ndarray, sr: int, threshold: float = 0.004) -> np.ndarray:
    if len(samples) == 0:
        return samples
    above = np.where(np.abs(samples) > threshold)[0]
    if len(above) == 0:
        return samples
    pad = int(0.03 * sr)
    start = max(0, int(above[0]) - pad)
    end = min(len(samples), int(above[-1]) + pad)
    return samples[start:end]


def _apply_subtle_studio_eq(samples: np.ndarray, sr: int) -> np.ndarray:
    """Gentle high-pass + subtle presence/warmth shaping without distortion or robotic artifacts."""
    if len(samples) < 64:
        return samples

    # 1. Remove sub-70Hz rumble
    hp_sos = signal.butter(2, 70.0, btype="highpass", fs=sr, output="sos")
    out = signal.sosfilt(hp_sos, samples)

    # 2. Gentle warm low-mid body (~210 Hz, +1.2 dB) & crisp diction (~3.4 kHz, +1.0 dB)
    low_band = signal.sosfilt(
        signal.butter(1, [140.0, 320.0], btype="bandpass", fs=sr, output="sos"),
        out,
    )
    clarity_band = signal.sosfilt(
        signal.butter(1, [2400.0, 4800.0], btype="bandpass", fs=sr, output="sos"),
        out,
    )
    shaped = out + 0.14 * low_band + 0.11 * clarity_band
    return shaped.astype(np.float32)


def _normalize_and_fade(samples: np.ndarray, sr: int) -> np.ndarray:
    if len(samples) == 0:
        return samples

    # Remove DC offset
    out = samples - np.mean(samples)

    # RMS loudness normalization (over active samples only)
    active = out[np.abs(out) > 0.005]
    rms = float(np.sqrt(np.mean(active**2))) if len(active) > 0 else float(np.sqrt(np.mean(out**2)))
    if rms > 1e-6:
        target_rms = 10.0 ** (TARGET_RMS_DBFS / 20.0)
        gain = min(4.5, target_rms / rms)
        out = out * gain

    # Soft-knee limiting below PEAK_LIMIT_LINEAR
    peak = float(np.max(np.abs(out)))
    if peak > PEAK_LIMIT_LINEAR:
        out = out * (PEAK_LIMIT_LINEAR / peak)

    # Click-free 8ms linear fade-in / fade-out
    fade_len = min(int(0.008 * sr), len(out) // 4)
    if fade_len > 1:
        ramp = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
        out[:fade_len] *= ramp
        out[-fade_len:] *= ramp[::-1]

    return np.clip(out, -0.99, 0.99).astype(np.float32)


def process_and_stitch_wav_segments(
    segments: Sequence[tuple[np.ndarray, int, int]],
    *,
    eq_enabled: bool = True,
    target_sr: int = TARGET_SAMPLE_RATE,
) -> tuple[bytes, int, float]:
    """Normalize, apply optional subtle EQ, stitch segments with natural pauses, and encode WAV."""
    processed_chunks: list[np.ndarray] = []

    for idx, (raw_samples, src_sr, pause_after_ms) in enumerate(segments):
        mono = _to_mono_float32(raw_samples)
        resampled = _resample_if_needed(mono, src_sr, target_sr)
        trimmed = _trim_silence(resampled, target_sr)
        if len(trimmed) == 0:
            continue

        if eq_enabled:
            trimmed = _apply_subtle_studio_eq(trimmed, target_sr)
        normalized = _normalize_and_fade(trimmed, target_sr)
        processed_chunks.append(normalized)

        if idx < len(segments) - 1 and pause_after_ms > 0:
            silence_samples = int((pause_after_ms / 1000.0) * target_sr)
            if silence_samples > 0:
                processed_chunks.append(np.zeros(silence_samples, dtype=np.float32))

    if not processed_chunks:
        combined = np.zeros(int(0.05 * target_sr), dtype=np.float32)
    else:
        combined = np.concatenate(processed_chunks)
        # Final master normalization across stitched sentences for completely consistent volume
        combined = _normalize_and_fade(combined, target_sr)

    buf = io.BytesIO()
    sf.write(buf, combined, target_sr, format="WAV", subtype="PCM_16")
    duration_sec = round(len(combined) / float(target_sr), 3)
    return buf.getvalue(), target_sr, duration_sec
