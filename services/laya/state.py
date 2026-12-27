"""Compact Laya state construction shared by the service and eval scripts."""

MAX_TEXT_CHARS = 600  # longer utterances go to Bonsai; never truncate away constraints


def compact_state(event: dict) -> dict:
    """Keep only what Laya needs; the question/options share its 512-token budget."""
    state = {"utterance": event["text"], "final": bool(event.get("is_final", True))}
    task = event.get("active_task")
    if task:
        state["active_task"] = {k: task[k] for k in ("goal", "status") if k in task}
    if event.get("tools"):
        state["tools"] = list(event["tools"])
    return state
