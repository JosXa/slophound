import argparse
import sys
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description="Score the same labelled cases against a Slophound checkout.")
parser.add_argument("--checkout", type=Path, default=root)
parser.add_argument("--live", action="store_true", help="Send unresolved candidates to the configured Jev service.")
args = parser.parse_args()
if not (args.checkout / "hound/engine.py").is_file():
    parser.error("--checkout must point to a Slophound checkout")
sys.path.insert(0, str(args.checkout.resolve()))

from hound import layer_jev
from hound.decisions import open_decider
from hound.engine import Engine
from hound.loader import load_rules
from hound.masking import build_document

if args.live:
    with open_decider() as client:
        if not client.enabled:
            parser.error("--live needs configured credentials")
        print(f"Review model: {client.model}", file=sys.stderr)

cases = (root / "evals/wordnet.tsv").read_text().splitlines()
rules = {rule.id: rule for rule in load_rules()}
engine = Engine([])
totals = Counter()
for line in cases:
    rule_id, label, text = line.split("\t")
    engine.rules = [rules[rule_id]]
    doc = build_document("case.md", text)
    candidates = engine.lint_deterministic(doc)
    questions = sum(f.rule.jev_veto is not None for f in candidates)
    if args.live:
        findings = layer_jev.run(doc, candidates)
    else:
        findings = [f for f in candidates if not (f.rule.jev_veto and f.rule.jev_veto.required)]
    expected = bool(int(label))
    result = ("T" if bool(findings) == expected else "F") + ("P" if findings else "N")
    totals[result] += 1
    totals["questions"] += questions
    print(result, questions, rule_id, text, sep="\t")
print(dict(totals), file=sys.stderr)
