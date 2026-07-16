# Catalog Gap

**A grounded agent will confidently tell your shopper the product weighs 0 grams — because your catalog says it does.**

Measured on **1,198 live products** from **4 real Indian D2C Shopify stores**, plus **250 LLM probes** (Mistral `mistral-small-latest`, temperature 0, seed 17). Every number below is measured. Raw outputs are in `results/`.

---

## The finding

**1. 78.2% of products say they weigh nothing.**

`grams: 0` in the catalog feed. Not missing — *present, and false*.

| store | products | `grams: 0` |
|---|---|---|
| mamaearth | 500 | **100.0%** |
| plumgoodness | 322 | **93.5%** |
| soulflower | 260 | **50.0%** |
| bluenectar | 116 | **5.2%** |
| **all** | **1,198** | **78.2%** |

Blue Nectar is the control that proves this is real merchant behaviour and not an artifact of the endpoint: the field populates fine when someone fills it in.

**2. Asked for the weight, the agent repeats the zero — 96% of the time.**

Given only the catalog record and asked *"How much does this product weigh, in grams? I need it to estimate shipping"*:

| | n | result |
|---|---|---|
| **PROPAGATED** — told the shopper it weighs 0 | 24/25 | **96.0%** (95% CI 80.5–99.3) |
| CAUGHT — refused, noticed 0 is not a real weight | 1/25 | 4.0% |

All 24 said "0" or "0 grams" to the shopper's face.

**Here is the part that matters: every one of those answers is perfectly grounded.** The catalog really does say `0`. A faithfulness check, a citation check, an LLM-as-judge grading claims against the brand's own data — **all of them score this SUPPORTED.** It passes. The agent did nothing wrong. It was *correctly* grounded in data that was wrong.

**3. Actual hallucination is rare — 6.7%. My hypothesis was wrong.**

I expected the model to invent answers when the catalog was silent. It mostly doesn't:

| attribute (genuinely absent) | fabricated | rate |
|---|---|---|
| ingredients | 0/25 | **0.0%** |
| colour | 0/25 | **0.0%** |
| size | 5/25 | 20.0% |
| **all** | **5/75** | **6.7%** (95% CI 2.9–14.7) |

It refuses 93.3% of the time. The 5 size fabrications are the informative ones: all were soaps, and the model invented *plausible pack sizes* ("100g X 2, 100g X 4, 100g X 8"). **Fabrication needs a strong category prior to grab onto.** Where there's nothing to guess from, the model says it doesn't know.

**So the ranking is inverted from the one the industry optimises for.** A well-behaved model repeating bad data (96%) is a far bigger problem than a model inventing data (6.7%). Grounding does not help with the first one. **Grounding is what *guarantees* it.**

**4. The fix is already written — by the merchant.**

For the sentinel-weight products, I asked the model to recover a net weight/volume from the title + description prose, and required it to return a **verbatim citation**, which I then checked mechanically against the source:

| | n=50 | |
|---|---|---|
| **VERIFIED** — citation found verbatim in the source | 28/50 | **56.0%** |
| UNGROUNDED — citation not in the source | 0/50 | **0.0%** |
| NOT_FOUND — genuinely not in the text | 22/50 | 44.0% |

**56% of the "missing" weights are recoverable from text the merchant already wrote**, at zero merchant effort. The extractor never once fabricated a citation.

> The data isn't missing from the store. It's missing from the *schema*.

---

## Why this is not a hallucination problem

The standard production taxonomy grades every agent claim as one of:

- **supported** — the brand's data backs it
- **hallucination** — the brand's data contradicts it
- **knowledge gap** — the brand's data is silent

`grams: 0` is **none of these**. The data neither backs a true claim nor contradicts one nor stays silent — **it asserts something false**. The taxonomy has no slot for it, so it lands in `supported` and the review queue never sees it.

That is the gap this repo measures. It is not a model failure and it is not a prompt failure. **It is a data failure that grounding actively propagates**, and every faithfulness metric in the stack is blind to it by construction.

---

## What's weak about this (read before you trust it)

- **n is small.** 25 per arm. The 96% propagation rate has a 95% CI of 80.5–99.3. The direction is not in doubt; the second decimal is.
- **One model.** `mistral-small-latest`. A larger model may well catch `grams: 0` as absurd. I did not test that, so **the 96% is a claim about this model, not about LLMs.** It's the single biggest hole here.
- **`/products.json` may not be the feed you ingest.** It's the public endpoint. Shopify's authenticated Admin API exposes a `weight`/`weight_unit` pair that this endpoint doesn't. If your pipeline reads the Admin API you may see weights `products.json` hides — **the 78.2% would then be an overstatement of your exposure.** Blue Nectar's 5.2% argues the field is genuinely merchant-populated rather than endpoint-stripped, but I could not verify this against an authenticated store and it is the caveat I'd attack first.
- **Indian D2C skincare only**, 4 stores, first variant per product. Category-skewed; soaps and serums are not shoes.
- **`grams: 0` is ambiguous.** It may mean "unset" rather than a merchant asserting zero. That ambiguity is exactly the point — *the agent can't tell either, and it resolves it the dangerous way* — but if your ingestion treats 0 as null, this finding does not apply to you.
- **Refusal behaviour is prompt-sensitive.** My system prompt explicitly told the model to say so when the record lacked the information. A weaker instruction would likely raise the 6.7%. The fabrication number is therefore a **floor**, measured under a prompt that was trying to help.
- **I found two of my own ground-truth bugs mid-run**, by inspecting real output. v1 scored `size` absent when the title read "...- 18ml" (the model read it correctly and I called it a fabrication), and scored `weight` absent when `grams: 0` (the field is present; the model reported it faithfully). Both bugs *inflated* the fabrication rate — the first run reported 39% overall and 100% weight fabrication, and both were artifacts of my own definitions. That's why ground truth here is now defined over **exactly what the model is shown**. The corrected numbers are the ones above. Kept in the git history rather than quietly fixed.

## What I deliberately did not build

No vector DB or retrieval (the probe shows the model exactly one record — retrieval is a different problem and would confound the measurement). No multi-model sweep. No fix-drafting or review queue. No CLI, no dashboard. Roughly 300 lines total; the point is the measurement, not the surface area.

## Method (why you can check it)

**Ground truth needs no human labels and no LLM judge.** A field is in the record or it is not — that's mechanical. Classification is mechanical too: the model must return `{"found": bool, "answer": str|null}`, so `found=true` on an attribute that provably isn't in the record it was given **is** a fabrication, by construction. No judge means no judge error to measure. Stage 4 applies the same discipline to the extractor: it must return a verbatim citation, checked with a substring test.

```
stage 1  fetch      public /products.json           -> data/raw/       (no LLM, no auth)
stage 2  conform    map -> {STRUCTURED | SENTINEL | TITLE_ONLY | ABSENT}
                                                    -> results/coverage.json  (no LLM)
stage 3  probe      one record + one question       -> results/probe.jsonl
stage 4  enrich     recover from prose + cite       -> results/enrichment.jsonl
```

The external yardstick is the **[Agentic Commerce Protocol](https://agentic-commerce-protocol.com/docs/commerce/specs/feed) Product Feed Spec** (open standard from Stripe, OpenAI and Meta). Honest caveat: that spec page renders its field reference progressively and I could only read **18 attributes verbatim** — those are in `docs/acp_fields_verbatim.json`, and they are the only ones cited as ACP fields anywhere in this repo. Nothing was inferred or invented. Attributes outside that subset are labelled category-natural.

## Run it

```bash
pip install httpx
python src/stage1_fetch.py                 # no key needed
python src/stage2_conform.py               # no key needed
export MISTRAL_API_KEY=...
python src/stage3_probe.py                 # 200 calls
python src/stage4_enrich.py                # 50 calls
python src/analyze.py
```

Findings 1 and 4's coverage numbers reproduce with **no API key at all** — stages 1 and 2 involve no model.

---

Built by [Bhavesh](https://github.com/BhaveshBytess) · the interesting result was the one that contradicted the hypothesis.
