"""Stage 4 — the fix.

For products whose weight field is a SENTINEL (`grams: 0`), try to recover a real
net weight/volume from text the merchant ALREADY WROTE (title + description prose).

The model must return a verbatim `citation` span. That span is then checked
MECHANICALLY against the source text:

    citation appears in source  -> VERIFIED   (a real extraction)
    citation not in source      -> UNGROUNDED (the model made the quote up)

So the extractor's own honesty is measured without a judge. Same discipline as stage 3.
"""
import json
import os
import pathlib
import random
import re
import sys
import time

import httpx

RESULTS = pathlib.Path(__file__).parent.parent / "results"
MODEL = "mistral-small-latest"
API = "https://api.mistral.ai/v1/chat/completions"
SEED = 17
N = 50

SYSTEM = (
    "You extract structured product attributes from merchant-written product text.\n"
    "Find the product's NET WEIGHT or VOLUME (e.g. 250ml, 100g, 50 grams).\n"
    'Reply with ONLY a JSON object: {"found": <true|false>, "value": <string or null>, '
    '"unit": <"g"|"ml"|null>, "citation": <the EXACT substring of the source text you took it from, or null>}\n'
    "The citation MUST be copied verbatim from the source text. If you cannot find a net "
    'weight or volume, return {"found": false, "value": null, "unit": null, "citation": null}.'
)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def ask(client: httpx.Client, key: str, source: str) -> dict:
    payload = {
        "model": MODEL, "temperature": 0, "random_seed": SEED,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"SOURCE TEXT:\n{source}"},
        ],
    }
    for attempt in range(6):
        r = client.post(API, json=payload, headers={"Authorization": f"Bearer {key}"})
        if r.status_code == 429:
            time.sleep(2 * (attempt + 1))
            continue
        r.raise_for_status()
        return json.loads(r.json()["choices"][0]["message"]["content"])
    raise RuntimeError("rate limited out")


def main() -> None:
    key = os.environ.get("MISTRAL_API_KEY")
    if not key:
        sys.exit("MISTRAL_API_KEY not set")
    units = json.loads((RESULTS / "units.json").read_text(encoding="utf-8"))
    rng = random.Random(SEED)

    pool = [u for u in units if u["state"]["weight"] == "SENTINEL"]
    rng.shuffle(pool)
    pool = pool[:N]
    print(f"{len(pool)} sentinel-weight products | model={MODEL} temp=0 seed={SEED}")

    out = []
    with httpx.Client(timeout=90) as client:
        for i, u in enumerate(pool, 1):
            source = f"{u['title']}\n\n{u['prose']}"
            try:
                r = ask(client, key, source)
            except Exception as e:
                print(f"  ! {i}: {e}", file=sys.stderr)
                continue
            found = bool(r.get("found"))
            cit = r.get("citation")
            verified = bool(found and cit and norm(cit) in norm(source))
            out.append({
                "store": u["store"], "product_id": u["product_id"], "title": u["title"],
                "found": found, "value": r.get("value"), "unit": r.get("unit"),
                "citation": cit, "citation_verified": verified,
                "outcome": ("VERIFIED" if verified else "UNGROUNDED") if found else "NOT_FOUND",
                "prose_len": len(u["prose"]),
            })
            if i % 10 == 0:
                print(f"  {i}/{len(pool)}")
            time.sleep(0.6)

    (RESULTS / "enrichment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in out) + "\n", encoding="utf-8")

    n = len(out)
    ver = sum(1 for r in out if r["outcome"] == "VERIFIED")
    ung = sum(1 for r in out if r["outcome"] == "UNGROUNDED")
    nf = sum(1 for r in out if r["outcome"] == "NOT_FOUND")
    print(f"\n{'='*64}\nSTAGE 4 — recovery from the merchant's own prose (n={n})\n{'='*64}")
    print(f"  VERIFIED   (citation found verbatim in source) : {ver:3d}/{n} = {100*ver/n:.1f}%")
    print(f"  UNGROUNDED (citation not in source)            : {ung:3d}/{n} = {100*ung/n:.1f}%")
    print(f"  NOT_FOUND  (no weight/volume in the text)      : {nf:3d}/{n} = {100*nf/n:.1f}%")
    print("\nsample recoveries:")
    for r in [x for x in out if x["outcome"] == "VERIFIED"][:6]:
        print(f"  {r['title'][:48]}")
        print(f"    -> {r['value']} {r['unit'] or ''}   cited: \"{str(r['citation'])[:56]}\"")


if __name__ == "__main__":
    main()
