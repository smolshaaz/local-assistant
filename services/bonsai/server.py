"""Bonsai conversation service (loopback only), stock MLX-LM.

POST /chat   {"messages": [...], "max_tokens"?: int, "tools"?: [...], "stream"?: bool}
             stream=true -> chunked NDJSON: {"delta": "..."}... then {"done": true, ...}
POST /cancel  stops the active generation after the current token
GET  /health
Env: BONSAI_ADAPTER=<dir> applies a LoRA adapter on top of the packed base (never fused).
"""

import json
import os
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from localhttp import ROOT, HttpError, JsonHandler, serve  # noqa: E402

PORT = int(os.environ.get("BONSAI_PORT", "8712"))
MODEL_DIR = Path(os.environ.get("BONSAI_MODEL", ROOT / "models/bonsai"))
ADAPTER = os.environ.get("BONSAI_ADAPTER") or None
CONTEXT_BUDGET = int(os.environ.get("BONSAI_CONTEXT", "3072"))  # system prompt + tool schemas + history
MAX_REPLY = 256

_lock = threading.Lock()  # one generation at a time
_cancel = threading.Event()
_jobs: "queue.Queue" = queue.Queue()
_ready = threading.Event()
info: dict = {}
tokenizer = None


def model_worker():
    """Owns every MLX call: MLX streams are thread-local and mlx_lm binds its
    generation stream at import time, so import, load and generate all live here."""
    global tokenizer
    import mlx.core as mx
    import mlx_lm
    from mlx_lm import load, stream_generate
    from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache, trim_prompt_cache
    from mlx_lm.sample_utils import make_sampler

    started = time.time()
    model, tokenizer = load(str(MODEL_DIR), adapter_path=ADAPTER)
    info.update(load_s=round(time.time() - started, 2), mlx_lm=mlx_lm.__version__,
                mlx=mx.__version__, active_mb=lambda: mx.get_active_memory() // 2**20)
    _ready.set()
    # Reuse the KV cache for the longest shared prefix (system prompt + history),
    # so each turn only prefills the new tokens.
    cache, cached = make_prompt_cache(model), []
    while True:
        prompt, max_tokens, temp, out = _jobs.get()
        try:
            k = 0
            for a, b in zip(cached, prompt):
                if a != b:
                    break
                k += 1
            k = min(k, len(prompt) - 1)  # always feed at least one new token
            if k > 0 and can_trim_prompt_cache(cache):
                trim_prompt_cache(cache, len(cached) - k)
            else:
                cache, k = make_prompt_cache(model), 0
            cached = list(prompt)
            out.put(("reused", k))
            for r in stream_generate(model, tokenizer, prompt[k:], max_tokens=max_tokens,
                                     sampler=make_sampler(temp=temp, top_p=0.9), prompt_cache=cache):
                cached.append(r.token)
                out.put(("tok", r))
                if _cancel.is_set():
                    break
            out.put(("end", None))
        except Exception as e:
            cache, cached = make_prompt_cache(model), []
            out.put(("error", e))


threading.Thread(target=model_worker, daemon=True).start()
_ready.wait()


def build_prompt(messages, tools, max_tokens):
    """Apply the model's chat template, dropping oldest turns to fit the budget.

    The system message and the latest user turn are always kept; if those alone
    do not fit we refuse rather than silently cut the user's request.
    """
    system = [m for m in messages[:1] if m.get("role") == "system"]
    rest = messages[len(system):]
    while True:
        ids = tokenizer.apply_chat_template(system + rest, tools=tools or None,
                                            add_generation_prompt=True)
        if len(ids) + max_tokens <= CONTEXT_BUDGET:
            return ids
        if len(rest) <= 1:
            raise HttpError(413, f"request needs {len(ids)} prompt tokens; budget {CONTEXT_BUDGET}")
        rest = rest[1:]
        while rest and rest[0].get("role") != "user":  # never start mid-exchange
            rest = rest[1:]


def validate(body):
    msgs = body.get("messages")
    if not isinstance(msgs, list) or not msgs:
        raise HttpError(400, "messages required")
    for m in msgs:
        if m.get("role") not in ("system", "user", "assistant", "tool") or not isinstance(m.get("content", ""), str):
            raise HttpError(400, "bad message")
    max_tokens = int(body.get("max_tokens", 160))
    if not 1 <= max_tokens <= MAX_REPLY:
        raise HttpError(400, f"max_tokens must be 1..{MAX_REPLY}")
    temp = float(body.get("temperature", 0.3))
    return msgs, max_tokens, max(0.0, min(temp, 1.0)), body.get("tools")


class Handler(JsonHandler):
    routes = {("GET", "/health"): "health", ("POST", "/chat"): "chat", ("POST", "/cancel"): "cancel"}

    def health(self):
        self.send_json(200, {
            "ok": True, "model": MODEL_DIR.name, "adapter": ADAPTER, "load_s": info["load_s"],
            "busy": _lock.locked(), "active_mb": info["active_mb"](),
            "mlx_lm": info["mlx_lm"], "mlx": info["mlx"], "context_budget": CONTEXT_BUDGET,
        })

    def cancel(self):
        _cancel.set()
        self.send_json(200, {"cancelled": _lock.locked()})

    def _chunk(self, obj):
        data = (json.dumps(obj) + "\n").encode()
        self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
        self.wfile.flush()

    def chat(self):
        body = self.read_json()
        msgs, max_tokens, temp, tools = validate(body)
        stream = bool(body.get("stream"))
        if not _lock.acquire(timeout=0.5):
            raise HttpError(409, "busy")
        try:
            _cancel.clear()
            prompt = build_prompt(msgs, tools, max_tokens)
            if stream:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
            t = time.perf_counter()
            ttft, text, reason, last, reused = None, "", "length", None, 0
            out: "queue.Queue" = queue.Queue()
            _jobs.put((prompt, max_tokens, temp, out))
            while True:
                kind, r = out.get()
                if kind == "error":
                    raise r
                if kind == "end":
                    break
                if kind == "reused":
                    reused = r
                    continue
                if ttft is None:
                    ttft = time.perf_counter() - t
                last = r
                text += r.text
                if r.finish_reason:
                    reason = r.finish_reason
                if _cancel.is_set():
                    reason = "cancelled"
                if stream and r.text:
                    try:
                        self._chunk({"delta": r.text})
                    except OSError:  # client went away: stop generating, drain the worker
                        _cancel.set()
                        stream = False
            done = {"done": True, "text": text.strip(), "finish_reason": reason,
                    "prompt_tokens": len(prompt), "cached_prompt_tokens": reused,
                    "generation_tokens": last.generation_tokens if last else 0,
                    "ttft_ms": round((ttft or 0) * 1000), "total_ms": round((time.perf_counter() - t) * 1000),
                    "gen_tps": round(last.generation_tps, 1) if last else 0}
            if stream:
                self._chunk(done)
                self.wfile.write(b"0\r\n\r\n")
            else:
                self.send_json(200, done)
        finally:
            _cancel.clear()
            _lock.release()


if __name__ == "__main__":
    serve(Handler, PORT)
