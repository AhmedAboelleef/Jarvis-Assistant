"""Persistent Python 3.14 worker process for local Kokoro ONNX synthesis."""

import base64
import io
import json
import sys

import soundfile as sf
from kokoro_onnx import Kokoro


def main() -> None:
    if len(sys.argv) < 3:
        sys.stderr.write("Usage: kokoro_worker.py <model_path> <voices_path>\n")
        sys.exit(2)

    model_path = sys.argv[1]
    voices_path = sys.argv[2]
    kokoro = Kokoro(model_path, voices_path)

    # Signal readiness
    sys.stdout.write(json.dumps({"ready": True, "voices": list(kokoro.get_voices())}) + "\n")
    sys.stdout.flush()

    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
            text = str(req["text"])
            voice = str(req.get("voice", "bm_george"))
            speed = float(req.get("speed", 0.95))
            lang = str(req.get("lang", "en-gb"))

            samples, sample_rate = kokoro.create(text, voice=voice, speed=speed, lang=lang)
            buf = io.BytesIO()
            sf.write(buf, samples, sample_rate, format="WAV", subtype="PCM_16")
            wav_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            resp = {"ok": True, "wav_base64": wav_b64, "sample_rate": int(sample_rate)}
        except Exception as exc:
            resp = {"ok": False, "error": str(exc)}

        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
