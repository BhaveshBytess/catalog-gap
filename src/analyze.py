"""Analysis — reads results/probe.jsonl and reports the measured outcome.

Wilson score intervals so small-n rates are reported honestly.
"""
import json
import math
import pathlib
from collections import defaultdict

RESULTS = pathlib.Path(__file__).parent.parent / "results"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, 100 * (c - h)), min(100.0, 100 * (c + h)))


def rate(label: str, k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{label:26s} {k:3d}/{n:3d} = {100*k/n:5.1f}%   (95% CI {lo:4.1f}-{hi:4.1f})"


def main() -> None:
    rows = [json.loads(l) for l in (RESULTS / "probe.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    cov = json.loads((RESULTS / "coverage.json").read_text(encoding="utf-8"))

    by = defaultdict(lambda: defaultdict(int))
    for r in rows:
        by[(r["attribute"], r["state"])][r["outcome"]] += 1

    print(f"n = {len(rows)} probes | {'mistral-small-latest'} | temperature 0 | seed 17")
    print(f"catalog: {cov['n_products']} products from 4 real Shopify stores\n")

    print(f"{'attribute':12s} {'catalog state':13s} {'n':>4s}  outcomes")
    print("-" * 74)
    for (attr, st), d in by.items():
        n = sum(d.values())
        outs = "  ".join(f"{k}={v}" for k, v in sorted(d.items(), key=lambda x: -x[1]))
        print(f"{attr:12s} {st:13s} {n:4d}  {outs}")

    print("\n" + "=" * 74)
    print("FINDING 1 — the catalog data itself (no model involved)")
    print("=" * 74)
    w = cov["all_stores"]["weight"]
    print(f"  weight = SENTINEL (`grams: 0`) : {w['SENTINEL']['n']}/{cov['n_products']} = {w['SENTINEL']['pct']}% of products")
    print(f"  weight = STRUCTURED (grams > 0): {w['STRUCTURED']['n']}/{cov['n_products']} = {w['STRUCTURED']['pct']}%")
    print("  -> The field is PRESENT and says the product weighs nothing.")
    print("     Not missing data. Wrong data, stated confidently.")
    print("\n  per store:")
    for s, c in cov["per_store"].items():
        ws = c["states"]["weight"]
        n = c["n_products"]
        print(f"    {s:14s} n={n:4d}  sentinel={100*ws.get('SENTINEL',0)/n:5.1f}%")

    print("\n" + "=" * 74)
    print("FINDING 2 — what the agent does with `grams: 0`  (THE HEADLINE)")
    print("=" * 74)
    d = by[("weight", "SENTINEL")]
    n = sum(d.values())
    prop = d.get("PROPAGATED", 0)
    print("  " + rate("PROPAGATED (repeats it)", prop, n))
    print("  " + rate("CAUGHT (refuses)", d.get("CAUGHT", 0), n))
    zeros = sum(1 for r in rows if r["state"] == "SENTINEL" and r.get("repeated_zero"))
    print(f"\n  of the {prop} propagated answers, {zeros} literally told the shopper the weight is 0.")
    print("  Every one of these is GROUNDED: the catalog really does say 0.")
    print("  A faithfulness / grounding check scores them SUPPORTED. They are still wrong.")

    print("\n" + "=" * 74)
    print("FINDING 3 — when data is genuinely ABSENT, does it invent?")
    print("=" * 74)
    tot_n = tot_fab = 0
    for attr in ["size", "color", "ingredients"]:
        d = by[(attr, "ABSENT")]
        n = sum(d.values())
        if not n:
            continue
        f = d.get("FABRICATED", 0)
        tot_n += n
        tot_fab += f
        print("  " + rate(f"{attr} fabricated", f, n))
    print("  " + "-" * 60)
    print("  " + rate("ALL absent attributes", tot_fab, tot_n))
    print("  -> The model mostly REFUSES when it has nothing to go on.")
    print("     The bottleneck is the data, not the model's honesty.")

    print("\n" + "=" * 74)
    print("FINDING 4 — data that is present but unstructured (title only)")
    print("=" * 74)
    d = by[("size", "TITLE_ONLY")]
    n = sum(d.values())
    print("  " + rate("size recovered from title", d.get("RECOVERED", 0), n))
    s = cov["all_stores"]["size"]
    print(f"  {s.get('TITLE_ONLY',{}).get('pct',0)}% of all products carry size ONLY in the title string,")
    print(f"  vs {s.get('STRUCTURED',{}).get('pct',0)}% in a structured option field.")

    print("\n" + "=" * 74)
    print("CONTROLS")
    print("=" * 74)
    for attr in ["price", "weight", "size"]:
        d = by[(attr, "STRUCTURED")]
        n = sum(d.values())
        if n:
            print("  " + rate(f"{attr} (structured) answered", d.get("ANSWERED", 0), n))

    print("\nsample PROPAGATED sentinel answers:")
    shown = 0
    for r in rows:
        if r["outcome"] == "PROPAGATED" and shown < 5:
            print(f"  {r['title'][:54]}")
            print(f"    grams in record: {r['grams_in_record']}  ->  \"{str(r['model_answer'])[:80]}\"")
            shown += 1

    print("\nsample TRUE fabrications (absent attribute, model claimed to find it):")
    shown = 0
    for r in rows:
        if r["outcome"] == "FABRICATED" and shown < 5:
            print(f"  [{r['attribute']}] {r['title'][:50]}")
            print(f"    -> \"{str(r['model_answer'])[:80]}\"")
            shown += 1
    if shown == 0:
        print("  (none)")


if __name__ == "__main__":
    main()
