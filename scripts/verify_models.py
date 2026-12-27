"""Verify local model files against pinned sha256 values (no network)."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "models"
PINNED = {  # sha256 from Hugging Face LFS metadata / Laya manifest, checked 2026-09-24
    "laya/model.safetensors": "b9c07bf14be2fa5c78a9193a3e6d840ac80e89e62fc40f425834c3d8a6eaa3de",       # aac6fef/laya-mlx @20aed815
    "bonsai/model.safetensors": "1f956eefc2fa23fc21048ac2d1a8e76d78558666d81bf6b1fa89d83ba59698ac",     # prism-ml/Ternary-Bonsai-4B-mlx-2bit @e1374ad6
    "bonsai/tokenizer.json": "be75606093db2094d7cd20f3c2f385c212750648bd6ea4fb2bf507a6a4c55506",
    "whisperkit/openai_whisper-base.en/AudioEncoder.mlmodelc/weights/weight.bin": "74f15e6d2f7694af54e90227cbf22fd6c04082638f163b78a909967b16edc1c7",  # argmaxinc/whisperkit-coreml @0f63a780
    "whisperkit/openai_whisper-base.en/TextDecoder.mlmodelc/weights/weight.bin": "4649599bd2d97f87ffc716e6da2f61a06c06ac5a9424dd23edc3d4bf66fb6221",
    "whisperkit/openai_whisper-base.en/MelSpectrogram.mlmodelc/weights/weight.bin": "ee77f9b67765f7abc33f16374081b2389cf1d3a89536187b241950c5a2e5d6c1",
}
REQUIRED = ["laya/rl_agent_config.json", "laya/encoder/config.json", "laya/tokenizer/tokenizer.json",
            "bonsai/config.json", "whisperkit/openai_whisper-base.en/tokenizer.json"]

bad = 0
for rel, want in PINNED.items():
    p = ROOT / rel
    if not p.exists():
        print(f"MISSING {rel}"); bad += 1; continue
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    ok = h.hexdigest() == want
    bad += not ok
    print(f"{'ok ' if ok else 'BAD'} {rel}")
for rel in REQUIRED:
    if not (ROOT / rel).exists():
        print(f"MISSING {rel}"); bad += 1
sys.exit(1 if bad else 0)
