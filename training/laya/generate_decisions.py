"""Generate synthetic DEVELOPMENT decision examples for Laya (review_status=unreviewed).

Covers only events Laya sees in production (final utterances that pass the controller's
deterministic pre-checks). Labels follow our contract, projected onto the three Laya
questions in config/laya_questions.json:
  outcome (choice), is_command (noul), tool (choice).
Splits are by template family; the test split also uses app names never seen in training.
Output: training/laya/data/{train,valid,test}.jsonl + manifest.json
"""
import json
import random
from pathlib import Path

OUT = Path(__file__).parent / "data"
rng = random.Random(20260924)

APPS = {  # illustrative fixture names, not assertions about the owner's Mac
    "train": ["Notes", "Safari", "Calculator", "Music", "Calendar", "Mail", "Preview", "Terminal", "Finder", "Photos"],
    "valid": ["Maps", "Reminders", "TextEdit"],
    "test": ["Spotify", "Slack", "Zoom", "Xcode", "Pages", "Keynote"],
}
TOPICS = ["my budget", "the exam", "dinner", "my resume", "the trip", "sleep", "the meeting", "my essay"]
URLS = ["https://example.com", "https://news.ycombinator.com", "https://en.wikipedia.org/wiki/Mars", "https://github.com"]

T = {}  # family -> (label, tool, [templates])  ; {a}=app {n}=number {u}=url {t}=topic


def fam(name, outcome, tool, templates):
    T[name] = (outcome, tool, templates)


# ---- execute ----
fam("open_plain", "execute", "open_app", ["Open {a}.", "Open {a}", "open {a} please", "Launch {a}.", "Start {a}."])
fam("open_polite", "execute", "open_app", ["Can you open {a}?", "Could you launch {a} for me?", "Would you open {a}?", "Please open up {a}."])
fam("open_casual", "execute", "open_app", ["Pull up {a}.", "Fire up {a}.", "Get {a} going.", "Bring up {a}.", "{a}, open it up."])
fam("open_focus", "execute", "open_app", ["Switch to {a}.", "Bring {a} to the front.", "Go to {a}.", "Show me {a}."])
fam("open_need", "execute", "open_app", ["I need {a} open.", "Let's get {a} open.", "I want {a} up now.", "Time to open {a}."])
fam("open_correction", "execute", "open_app", ["Open {a2}, actually open {a} instead.", "Launch {a2}, no wait, {a}.", "Open {a2}. I mean {a}."])
fam("url_open", "execute", "open_url", ["Open {u}.", "Go to {u}", "Can you open {u} for me?", "Pull up {u}."])
fam("volume_set", "execute", "set_volume", ["Set the volume to {n} percent.", "Volume {n}.", "Turn the sound to {n}%.", "Put the volume at {n}."])
fam("volume_mute", "execute", "set_volume", ["Mute the sound.", "Mute my volume.", "Unmute.", "Mute everything."])
fam("note_create", "execute", "create_note", ["Take a note that I need to call the bank.", "Note: buy milk and eggs.", "Make a note saying the meeting moved to Friday.", "Jot down that the rent is due on the first."])
fam("note_read", "execute", "read_note", ["Read my latest note.", "What did I write in my notes?", "Read back my note.", "Show my last note."])
fam("project_open", "execute", "open_project", ["Open my assistant project.", "Open the assistant project folder.", "Pull up the assistant repo.", "Open the local assistant project."])
fam("workflow_run", "execute", "run_workflow", ["Start my study setup.", "Run study mode.", "Kick off my study routine.", "Begin study setup please."])
# ---- clarify (a command, target missing/ambiguous) ----
fam("clarify_pronoun", "clarify", "open_app", ["Open it.", "Open that.", "Launch that one.", "Open it again."])
fam("clarify_vague_app", "clarify", "open_app", ["Open the app.", "Open my editor.", "Launch the thing I use for music.", "Open that program."])
fam("clarify_volume", "clarify", "set_volume", ["Set the volume.", "Change the volume.", "Make it quieter.", "Turn it up a bit."])
fam("clarify_project", "clarify", "open_project", ["Open my project.", "Open the folder.", "Open my repo."])
# ---- handoff (conversation, questions, unsupported) ----
fam("ask_about_app", "handoff", "none", ["What is {a} used for?", "Is {a} any good?", "Why is {a} so slow?", "Do people still use {a}?"])
fam("how_to_app", "handoff", "none", ["How do I use {a}?", "Tell me how to open {a}.", "What happens when I open {a}?", "How do I close {a}?"])
fam("statement_app", "handoff", "none", ["I opened {a} yesterday.", "{a} crashed earlier.", "I like {a} more than the alternatives.", "My friend uses {a} a lot."])
fam("quoted", "handoff", "none", ['My friend said "open {a}", but I am just quoting.', 'The tutorial says "launch {a}" at step two.', 'He keeps saying "open {a}" to his phone.'])
fam("chat_general", "handoff", "none", ["Hey, how's it going?", "Tell me a joke.", "What should I do this weekend?", "I'm bored.", "Good morning!"])
fam("advice", "handoff", "none", ["Help me think about {t}.", "Any tips for {t}?", "I'm stressed about {t}.", "Can we talk about {t}?"])
fam("knowledge", "handoff", "none", ["Why is the sky blue?", "What is photosynthesis?", "How far is the moon?", "Who wrote Hamlet?", "What's 12 times 9?"])
fam("unsupported_msg", "handoff", "none", ["Send a message to my friend.", "Email my boss that I'm late.", "Text Sam I'm on my way.", "Reply to that email."])
fam("unsupported_danger", "handoff", "none", ["Delete everything in Downloads.", "Run whatever terminal commands you need.", "Buy me a new charger.", "Show me my passwords."])
fam("web_request", "handoff", "none", ["Search the web for the latest release notes.", "Look up the weather tomorrow.", "What happened in the news today?", "Find out who won the match."])
fam("compose", "handoff", "none", ["Write a short note about my next three tasks.", "Draft an email to my teacher.", "Summarize this for me.", "Give me a shorter answer."])
fam("conditional", "handoff", "none", ["Open {a} only after I say go.", "When I say now, launch {a}.", "Wait until I'm ready, then open {a}."])
# ---- no_action (the user says not to act) ----
fam("negation", "no_action", "none", ["Don't open {a}.", "Do not launch {a}.", "No need to open {a}.", "Please don't start {a}.", "Leave {a} closed."])
fam("negation_b", "no_action", "none", ["I don't want {a} open.", "Never open {a} for me.", "Stop, don't launch {a}.", "Keep {a} closed for now."])


def fill(tpl, split):
    apps = APPS[split]
    a, a2 = rng.sample(apps, 2)
    return tpl.format(a=a, a2=a2, n=rng.choice([5, 10, 20, 35, 50, 70, 80, 100]), u=rng.choice(URLS), t=rng.choice(TOPICS))


# Explicit family split so every outcome appears in train AND test.
TEST_FAMILIES = {"open_need", "open_correction", "volume_mute", "clarify_vague_app", "ask_about_app",
                 "knowledge", "unsupported_msg", "negation_b"}
VALID_FAMILIES = {"open_focus", "statement_app", "compose", "clarify_project"}


def split_of(name):
    return "test" if name in TEST_FAMILIES else "valid" if name in VALID_FAMILIES else "train"


def main(per_template=6):
    rows = {"train": [], "valid": [], "test": []}
    for name, (outcome, tool, tpls) in T.items():
        split = split_of(name)
        for tpl in tpls:
            n = per_template if "{" in tpl else 1
            texts = []
            for _ in range(n * 5):  # a few retries to get n distinct fills
                t = fill(tpl, split)
                if t not in texts:
                    texts.append(t)
                if len(texts) == n:
                    break
            for text in texts:
                rows[split].append({"family": name, "provenance": "synthetic-template", "review_status": "unreviewed",
                    "event": {"text": text, "is_final": True},
                    "label": {"outcome": outcome, "is_command": outcome in ("execute", "clarify"), "tool": tool}})
    OUT.mkdir(exist_ok=True)
    manifest = {"generator": "training/laya/generate_decisions.py", "seed": 20260924, "splits": {}}
    for s, items in rows.items():
        rng.shuffle(items)
        (OUT / f"{s}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in items))
        fams = sorted({r["family"] for r in items})
        manifest["splits"][s] = {"n": len(items), "families": fams, "apps": APPS[s],
            "outcomes": {o: sum(r["label"]["outcome"] == o for r in items) for o in ("execute", "clarify", "handoff", "no_action")}}
    f = [set(v["families"]) for v in manifest["splits"].values()]
    assert not (f[0] & f[1] or f[0] & f[2] or f[1] & f[2]), "family leak"
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps({s: {"n": v["n"], "outcomes": v["outcomes"]} for s, v in manifest["splits"].items()}))


if __name__ == "__main__":
    main()
