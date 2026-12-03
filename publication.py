"""Compare independent scores and record the conditions for a formal release."""
import difflib


TARGET = 20
STEP = 0.5
POLICY = {"target_version": TARGET, "minimum_gain_per_case": STEP}


def totals(feedback):
    return {case: {"points": entry["coverage"]["points"], "maximum": entry["coverage"]["items"]}
            for case, entry in feedback["cases"].items()}


def headroom(version, scores):
    required = (TARGET - version) * STEP
    return {case: {"available": score["maximum"] - score["points"], "required": required}
            for case, score in scores.items()}


def insufficient(space):
    return [case for case, values in space.items() if values["available"] < values["required"]]


def comparison(parent, candidate):
    results = {}
    for case, old in parent["cases"].items():
        new = candidate["cases"][case]
        old_items = {item["id"]: item["score"] for item in old["items"]}
        new_items = {item["id"]: item["score"] for item in new["items"]}
        if old_items.keys() != new_items.keys() or old["coverage"]["items"] != new["coverage"]["items"]:
            raise ValueError(f"Different scorecards for {case}")
        before, after = old["coverage"]["points"], new["coverage"]["points"]
        changes = {key: [value, new_items[key]] for key, value in old_items.items() if value != new_items[key]}
        results[case] = {"parent": before, "candidate": after, "maximum": new["coverage"]["items"],
                         "gain": after - before, "item_changes": changes}
    return results


def eligible(results):
    return all(row["gain"] >= STEP for row in results.values())


def skill_diff(parent, candidate, changed):
    lines = []
    for name in changed:
        original = parent / name
        before = original.read_text(encoding="utf-8").splitlines(keepends=True) if original.exists() else []
        after = (candidate / name).read_text(encoding="utf-8").splitlines(keepends=True)
        for line in difflib.unified_diff(before, after, fromfile="parent/" + name if original.exists() else "/dev/null",
                                         tofile="candidate/" + name):
            lines.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(lines)
