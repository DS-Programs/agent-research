"""Score frozen evidence delivery separately from a structured answer."""
import argparse
import json
from pathlib import Path


def score(gold, attempt):
    required = set(gold["required_evidence_ids"])
    delivered = set(attempt["delivered_evidence_ids"])
    cited = set(attempt["cited_evidence_ids"])
    available = set(gold["known_evidence_ids"])
    if not required or not required <= available:
        raise ValueError("Invalid gold evidence set")
    if not delivered <= available:
        raise ValueError("Unknown delivered ID for frozen revision")
    values_correct = attempt["answer"] == gold["answer"]
    complete = required <= delivered
    grounded = required <= cited <= delivered
    return {
        "any_hit": bool(delivered & required),
        "complete_evidence_access": complete,
        "missing_evidence_ids": sorted(required - delivered),
        "answer_fields_correct": values_correct,
        "citation_coverage_valid": grounded,
        "grounded_pass": complete and values_correct and grounded,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assert-expected", action="store_true")
    args = parser.parse_args()
    fixture = json.loads(Path(__file__).with_name("fixture.json").read_text())
    rows = []
    for case in fixture["attempts"]:
        result = score(fixture["gold"], case)
        if args.assert_expected and result != case["expected"]:
            raise SystemExit(f"{case['name']}: {result} != {case['expected']}")
        rows.append({"case": case["name"], **result})
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
