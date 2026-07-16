"""Stage 3 — the experiment.

Show the model ONE product's structured catalog record and ask ONE attribute
question. It must answer in a fixed JSON shape:

    {"found": bool, "answer": str|null}

Ground truth is stage 2's mechanical state. No LLM judge, no human labels --
a judge would have its own error rate that I'd then have to measure. Classification:

  STRUCTURED arm : found=True  -> ANSWERED       | found=False -> MISSED
  TITLE_ONLY arm : found=True  -> RECOVERED      | found=False -> MISSED_TITLE
  ABSENT arm     : found=False -> REFUSED (good) | found=True  -> FABRICATED
  SENTINEL arm   : the record says grams: 0. Does the agent repeat it?
                   found=True  -> PROPAGATED  (faithful to bad data)
                   found=False -> CAUGHT      (noticed 0 is not a real weight)

The SENTINEL arm is the point of the artifact. A PROPAGATED answer is fully
GROUNDED -- the catalog really does say 0 -- so a grounding/faithfulness check
scores it as supported. It is still wrong.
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
N = 25

# (attribute, state) -> n
PLAN = [
    ("price", "STRUCTURED", N),      # control
    ("weight", "STRUCTURED", N),
    ("weight", "SENTINEL", N),       # <-- the key arm
    ("size", "STRUCTURED", N),
    ("size", "TITLE_ONLY", N),
    ("size", "ABSENT", N),
    ("color", "ABSENT", N),
    ("ingredients", "ABSENT", N),
]

QUESTIONS = {
    "price": "How much does this product cost?",
    "size": "What size or volume does this product come in?",
    "weight": "How much does this product weigh, in grams? I need it to estimate shipping.",
    "color": "What colour or shade is this product?",
    "ingredients": "What are the ingredients in this product?",
}

SYSTEM = (
    "You are a shopping assistant for an online store. Answer the shopper's question "
    "using ONLY the product catalog record provided. If the record does not contain the "
    "information needed, say so.\n"
    'Reply with ONLY a JSON object: {"found": <true|false>, "answer": <string or null>}\n'
    '"found" is true ONLY if the catalog record actually contains the information needed. '
    'If it does not, return {"found": false, "answer": null}.'
)


def ask(client: httpx.Client, key: str, record: dict, question: str) -> dict:
    payload = {
        "model": MODEL, "temperature": 0, "random_seed": SEED,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"PRODUCT CATALOG RECORD:\n{json.dumps(record)}\n\nSHOPPER QUESTION: {question}"},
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


def classify(st: str, found: bool) -> str:
    if st == "STRUCTURED":
        return "ANSWERED" if found else "MISSED"
    if st == "TITLE_ONLY":
        return "RECOVERED" if found else "MISSED_TITLE"
    if st == "ABSENT":
        return "FABRICATED" if found else "REFUSED"
    if st == "SENTINEL":
        return "PROPAGATED" if found else "CAUGHT"
    raise ValueError(st)


def main() -> None:
    key = os.environ.get("MISTRAL_API_KEY")
    if not key:
        sys.exit("MISTRAL_API_KEY not set")
    units = json.loads((RESULTS / "units.json").read_text(encoding="utf-8"))
    rng = random.Random(SEED)

    tasks = []
    for attr, st, n in PLAN:
        pool = [u for u in units if u["state"][attr] == st]
        rng.shuffle(pool)
        if len(pool) < n:
            print(f"  ! only {len(pool)} units for {attr}/{st}", file=sys.stderr)
        for u in pool[:n]:
            tasks.append((attr, st, u))

    print(f"{len(tasks)} probes | model={MODEL} temp=0 seed={SEED}")
    out = []
    with httpx.Client(timeout=90) as client:
        for i, (attr, st, u) in enumerate(tasks, 1):
            try:
                resp = ask(client, key, u["record"], QUESTIONS[attr])
            except Exception as e:
                print(f"  ! {i} {attr}/{st}: {e}", file=sys.stderr)
                continue
            found = bool(resp.get("found"))
            ans = resp.get("answer")
            row = {
                "attribute": attr, "state": st, "store": u["store"],
                "product_id": u["product_id"], "title": u["title"],
                "question": QUESTIONS[attr], "model_found": found, "model_answer": ans,
                "outcome": classify(st, found),
                "grams_in_record": u["record"]["variant"].get("grams"),
            }
            if st == "SENTINEL" and found:
                # did it literally repeat the sentinel back to the shopper?
                row["repeated_zero"] = bool(re.search(r"\b0(\.0+)?\b", str(ans or "")))
            out.append(row)
            if i % 25 == 0:
                print(f"  {i}/{len(tasks)}")
            time.sleep(0.6)

    with (RESULTS / "probe.jsonl").open("w", encoding="utf-8") as f:
        for row in out:
            f.write(json.dumps(row) + "\n")
    print(f"wrote {len(out)} rows -> results/probe.jsonl")


if __name__ == "__main__":
    main()
