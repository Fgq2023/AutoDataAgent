"""Build the nine protocol answers directly from independent raw histograms."""

import argparse
import json
from pathlib import Path

import scale_gold
import star_scale


def answers(groups, edges, minimum):
    """The final request counts the same inclusive tail tested by request 2."""
    a, b, c, d = edges
    tests = (
        ((c + d) // 2, 50),
        ((b + c) // 2, 10),
        ((a + b) // 2, 50),
        ((c + d) // 2, 5),
        (b + (c - b) // 3, 20),
        (c + 2 * (d - c) // 3, 15),
        (a + (b - a) // 3, 60),
    )
    result = [{} for _ in range(9)]
    for group, histogram in groups.items():
        n = sum(histogram.values())
        if n < minimum:
            continue

        def tail(threshold):
            return sum(count for score, count in histogram.items() if score >= threshold)

        result[0][group] = [n, *map(tail, edges)]
        for index, (threshold, percent) in enumerate(tests, start=1):
            result[index][group] = 100 * tail(threshold) >= percent * n
        result[8][group] = tail((b + c) // 2)
    return result


def build(raw):
    protocol = json.loads(Path(__file__).with_name("protocol.json").read_text(encoding="utf-8"))
    if protocol["schema"] != "av2-development-1" or len(protocol["requests"]) != 9:
        raise ValueError("Unexpected protocol")
    output, synthetic = {}, {}
    for family in protocol["family_order"]:
        minimum = protocol["min_group"][family[0]]
        if family in protocol["primary"]:
            groups = scale_gold.gold(raw, family)
            output[family] = answers(groups, protocol["edges"][family], minimum)
        else:
            if family[0] != "S" or family[-1] not in ("G", "P"):
                raise ValueError(f"Unknown synthetic family {family!r}")
            parts = int(family[1:-1])
            # The two encodings use identical synthetic records.
            if parts not in synthetic:
                groups = star_scale.gold(parts)
                synthetic[parts] = answers(groups, protocol["edges"]["S"], minimum)
            output[family] = synthetic[parts]
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rawdir", type=Path)
    parser.add_argument("outfile", type=Path)
    args = parser.parse_args()
    payload = json.dumps(build(args.rawdir), ensure_ascii=False, allow_nan=False,
                         separators=(",", ":"))
    args.outfile.write_text(payload, encoding="utf-8")
