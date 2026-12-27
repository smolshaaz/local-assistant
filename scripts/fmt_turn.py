"""Pretty-print controller NDJSON turn events (used by scripts/ask)."""
import json
import sys

for line in sys.stdin:
    e = json.loads(line)
    t = e["type"]
    if t == "decision":
        laya = e.get("laya") or {}
        sig = f" laya[cmd={laya.get('is_command', 0):.2f} p_exec={laya.get('p_execute', 0):.2f}]" if laya else ""
        print(f"[decision] {e['outcome']} ({e['reason']}) tool={e.get('tool')} args={e.get('args')}{sig} {e['decision_ms']}ms")
    elif t == "action":
        print(f"[action] ok={e['ok']} verified={e['verified']} {e['action_ms']}ms")
    elif t == "delta":
        print(e["text"], end="", flush=True)
    elif t == "reply":
        if e.get("ttft_ms") is not None:
            print(f"\n[assistant] (ttft {e['ttft_ms']}ms, {e['gen_tps']} tok/s)")
        else:
            print(f"[assistant] {e['text']}")
    elif t == "done":
        print(f"[done] {e['total_ms']}ms")
