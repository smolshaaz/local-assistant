"""Convert conversation fixtures to MLX-LM chat JSONL with the PRODUCTION system prompt.

Splits by family (a family never spans splits). Output: training/bonsai/data/{train,valid,test}.jsonl
plus manifest.json with provenance. Usage: python convert.py
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent / "data"
SOURCES = [ROOT / "data/conversation_seeds.jsonl", ROOT / "data/bonsai_extra.jsonl"]
SYSTEM = (ROOT / "config/bonsai_system.txt").read_text().strip()

# Held-out families: never trained on, never used for prompt tuning.
TEST = {"no_markdown_lists", "no_web_evidence", "identity", "no_fake_search", "clarify_ambiguous", "cancel_limits"}
VALID = {"greetings", "brief_style", "single_question"}


def split_of(family: str) -> str:
    return "test" if family in TEST else "valid" if family in VALID else "train"


def main():
    rows = {"train": [], "valid": [], "test": []}
    for src in SOURCES:
        for line in src.read_text().splitlines():
            r = json.loads(line)
            msgs = [m for m in r["messages"] if m["role"] in ("user", "assistant")]
            assert msgs and msgs[-1]["role"] == "assistant", r["id"]
            rows[split_of(r["family"])].append({"id": r["id"], "family": r["family"],
                "messages": [{"role": "system", "content": SYSTEM}] + msgs})
    OUT.mkdir(exist_ok=True)
    manifest = {"system_prompt_sha256": hashlib.sha256(SYSTEM.encode()).hexdigest(),
                "sources": [str(s.relative_to(ROOT)) for s in SOURCES], "review_status": "unreviewed synthetic",
                "splits": {}}
    for name, items in rows.items():
        # MLX-LM only reads "messages"; ids/families stay in the manifest for provenance.
        (OUT / f"{name}.jsonl").write_text("".join(json.dumps({"messages": x["messages"]}) + "\n" for x in items))
        manifest["splits"][name] = {"n": len(items), "families": sorted({x["family"] for x in items}),
                                    "ids": [x["id"] for x in items]}
    fams = [set(v["families"]) for v in manifest["splits"].values()]
    assert not (fams[0] & fams[1] or fams[0] & fams[2] or fams[1] & fams[2]), "family leak across splits"
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print({k: v["n"] for k, v in manifest["splits"].items()})


if __name__ == "__main__":
    main()
