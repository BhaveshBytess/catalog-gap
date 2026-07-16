"""Stage 2 — classify, MECHANICALLY, what state each attribute is in for each product.

This is the ground truth for stage 3. No LLM, no human labelling: the field is in
the record or it is not. That is the artifact's core defensibility claim.

  v2 (2026-07-17). v1 of this file had TWO ground-truth bugs, found by inspecting
  real probe output rather than by trusting the design:
    (1) `size` was scored absent whenever `options` lacked a size, even when the
        title literally read "...- 18ml". The model read it out of the title and was
        scored as fabricating. It was not: the value WAS in the record it was given.
    (2) `weight` was scored absent when grams == 0. But the FIELD IS PRESENT with
        value 0. The model dutifully answered "0 grams". That is faithful reporting
        of a sentinel, not invention -- a different and more interesting failure.
  Both bugs inflated the fabrication rate. Ground truth must be defined over what
  the model is ACTUALLY SHOWN. That is what this version does.

Four states:
  STRUCTURED  - a dedicated structured field holds a usable value
  SENTINEL    - the field EXISTS but holds a placeholder (grams: 0). Present and wrong.
  TITLE_ONLY  - not in a structured field, but the value is in the title string
  ABSENT      - nowhere in the record the model is shown

ACP anchoring, stated honestly: the ACP Product Feed Spec is the external standard.
Only 18 of its attributes could be read verbatim from the public spec page
(docs/acp_fields_verbatim.json). ACP names are cited only where verified. Nothing invented.
"""
import json
import pathlib
import re

RAW = pathlib.Path(__file__).parent.parent / "data" / "raw"
RESULTS = pathlib.Path(__file__).parent.parent / "results"

STRUCTURED, SENTINEL, TITLE_ONLY, ABSENT = "STRUCTURED", "SENTINEL", "TITLE_ONLY", "ABSENT"

ACP = {
    "color": ("color", "Recommended (apparel)"),
    "size": ("size", "Recommended (apparel)"),
    "sku": ("offer_id", "Recommended"),
    "brand": ("seller_name", "Required / Display"),
    "shipping": ("shipping", "Required where applicable"),
    "price": (None, "category-natural"),
    "weight": (None, "category-natural; shipping-relevant"),
    "ingredients": (None, "category-natural (skincare)"),
}

SIZE_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:ml|ML|mL|g|gm|gms|gram|grams|kg|l|L|litre|liter|oz)\b")
COLOR_WORDS = ("black", "white", "red", "blue", "green", "pink", "brown", "beige", "nude",
               "gold", "silver", "purple", "yellow", "orange", "grey", "gray", "maroon")


def _options(p: dict) -> dict:
    out = {}
    for o in p.get("options") or []:
        name = (o.get("name") or "").strip().lower()
        vals = [v for v in (o.get("values") or []) if v and v != "Default Title"]
        if name and vals:
            out[name] = vals
    return out


def state(attr: str, p: dict, v: dict) -> str:
    """Mechanical state of an attribute, defined over WHAT THE MODEL IS SHOWN."""
    opts = _options(p)
    title = p.get("title") or ""

    if attr == "brand":
        return STRUCTURED if (p.get("vendor") or "").strip() else ABSENT
    if attr == "price":
        return STRUCTURED if (v.get("price") or "").strip() else ABSENT
    if attr == "sku":
        return STRUCTURED if (v.get("sku") or "").strip() else ABSENT

    if attr == "weight":
        g = v.get("grams")
        if g is None:
            return ABSENT
        if g > 0:
            return STRUCTURED
        return SENTINEL  # the field is present and says the product weighs nothing

    if attr == "size":
        if any(k in ("size", "volume", "quantity", "pack size", "weight") for k in opts):
            return STRUCTURED
        return TITLE_ONLY if SIZE_RE.search(title) else ABSENT

    if attr == "color":
        if any(k in ("color", "colour", "shade") for k in opts):
            return STRUCTURED
        return TITLE_ONLY if any(w in title.lower() for w in COLOR_WORDS) else ABSENT

    if attr == "shipping":
        return ABSENT  # /products.json carries no shipping field at all
    if attr == "ingredients":
        return ABSENT  # not a Shopify structured field; never in the record shown
    raise ValueError(attr)


def record_for_model(p: dict, v: dict) -> dict:
    """EXACTLY what stage 3 shows the model: the structured feed record.

    body_html is EXCLUDED -- this is what an agent ingests from the feed.
    Stage 4 adds prose back and re-measures; that contrast is the point.
    """
    return {
        "title": p.get("title"),
        "vendor": p.get("vendor"),
        "product_type": p.get("product_type"),
        "tags": p.get("tags"),
        "options": p.get("options"),
        "variant": {
            "title": v.get("title"), "sku": v.get("sku"), "price": v.get("price"),
            "grams": v.get("grams"), "available": v.get("available"),
            "option1": v.get("option1"), "option2": v.get("option2"), "option3": v.get("option3"),
        },
    }


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def main() -> None:
    RESULTS.mkdir(exist_ok=True)
    units, per_store = [], {}

    for f in sorted(RAW.glob("*.json")):
        store = f.stem
        products = json.loads(f.read_text(encoding="utf-8"))
        if not products:
            continue
        tally = {a: {} for a in ACP}
        n = 0
        for p in products:
            variants = p.get("variants") or []
            if not variants:
                continue
            v = variants[0]
            n += 1
            st = {a: state(a, p, v) for a in ACP}
            for a in ACP:
                tally[a][st[a]] = tally[a].get(st[a], 0) + 1
            units.append({
                "store": store, "product_id": p.get("id"), "title": p.get("title"),
                "record": record_for_model(p, v),
                "prose": strip_html(p.get("body_html") or "")[:2500],
                "state": st,
            })
        per_store[store] = {"n_products": n, "states": tally}

    total = len(units)
    agg = {a: {} for a in ACP}
    for a in ACP:
        for u in units:
            s = u["state"][a]
            agg[a][s] = agg[a].get(s, 0) + 1

    out = {
        "acp_note": "ACP names cited only where read verbatim; see docs/acp_fields_verbatim.json",
        "acp_map": {a: {"acp_field": ACP[a][0], "acp_requirement": ACP[a][1]} for a in ACP},
        "n_products": total,
        "all_stores": {a: {s: {"n": c, "pct": round(100 * c / total, 1)} for s, c in agg[a].items()} for a in ACP},
        "per_store": per_store,
    }
    (RESULTS / "coverage.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    (RESULTS / "units.json").write_text(json.dumps(units), encoding="utf-8")

    print(f"{total} products from {len(per_store)} real Shopify stores\n")
    print(f"{'attribute':12s} {'ACP field':11s} {'STRUCTURED':>11s} {'SENTINEL':>9s} {'TITLE_ONLY':>11s} {'ABSENT':>8s}")
    print("-" * 68)
    for a in ACP:
        d = agg[a]
        acp = ACP[a][0] or "-"
        def pc(s): return f"{100*d.get(s,0)/total:.1f}%" if d.get(s) else "-"
        print(f"{a:12s} {acp:11s} {pc(STRUCTURED):>11s} {pc(SENTINEL):>9s} {pc(TITLE_ONLY):>11s} {pc(ABSENT):>8s}")

    print("\nweight state per store (the sentinel story):")
    for s, c in per_store.items():
        w = c["states"]["weight"]
        n = c["n_products"]
        print(f"  {s:14s} n={n:4d}  STRUCTURED={100*w.get(STRUCTURED,0)/n:5.1f}%  SENTINEL(grams:0)={100*w.get(SENTINEL,0)/n:5.1f}%")


if __name__ == "__main__":
    main()
