"""Laya decision service (loopback only). Hosts the model; the controller owns the contract.

POST /predict {"event": {...}}                -> answers to config/laya_questions.json
POST /predict {"state": {...}, "questions": {...}}  -> raw answers to custom questions
GET  /health
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
import laya_mlx as laya  # noqa: E402
import mlx.core as mx  # noqa: E402
from localhttp import ROOT, HttpError, JsonHandler, serve  # noqa: E402

from state import MAX_TEXT_CHARS, compact_state  # noqa: E402

PORT = int(os.environ.get("LAYA_PORT", "8711"))
MODEL_DIR = Path(os.environ.get("LAYA_MODEL", ROOT / "models/laya"))
QUESTIONS = json.loads((ROOT / "config/laya_questions.json").read_text())["questions"]

_lock = threading.Lock()  # one model request at a time
_started = time.time()
agent = laya.load(str(MODEL_DIR))
LOAD_S = round(time.time() - _started, 2)


def state_fits(state, questions) -> bool:
    """True when no question's state tokens were cut by the 512-token window."""
    items, _ = agent.prepare(state, questions)
    st_len = len(agent.tok(json.dumps(state, ensure_ascii=False), add_special_tokens=False)["input_ids"])
    limit = agent.cfg.get("max_len", 512)
    return all(len(it["ids"]) < limit for it in items) and st_len < limit - 200


class Handler(JsonHandler):
    routes = {("GET", "/health"): "health", ("POST", "/predict"): "predict"}

    def health(self):
        self.send_json(200, {
            "ok": True, "model": str(MODEL_DIR.name), "load_s": LOAD_S,
            "active_mb": mx.get_active_memory() // 2**20,
            "laya_mlx": laya.__version__, "mlx": mx.__version__,
        })

    def predict(self):
        body = self.read_json()
        if "event" in body:
            event = body["event"]
            if not isinstance(event, dict) or not isinstance(event.get("text"), str):
                raise HttpError(400, "event.text required")
            if len(event["text"]) > MAX_TEXT_CHARS:
                return self.send_json(200, {"fits": False, "answers": None})
            state, questions = compact_state(event), QUESTIONS
        else:
            state, questions = body.get("state"), body.get("questions")
            if state is None or not isinstance(questions, dict):
                raise HttpError(400, "state and questions required")
        with _lock:
            t = time.perf_counter()
            fits = state_fits(state, questions)
            result = agent.predict(state, questions) if fits else {"answers": None, "usage": {}}
            ms = (time.perf_counter() - t) * 1000
        self.send_json(200, {"fits": fits, "answers": result["answers"],
                             "input_tokens": result["usage"].get("input_tokens"),
                             "ms": round(ms, 1)})


if __name__ == "__main__":
    serve(Handler, PORT)
