# A fake model that answers every step of the pipeline, so pipeline and eval tests never call the real model.
import json
from types import SimpleNamespace

# Two reviews: a clear complaint, and a sarcastic one the extractor is unsure about (the voters call it a problem).
REVIEWS_CSV = (
    "id,product,buyer,date,rating,comment\n"
    "R1,Jacket,Ana Lopez,2026-03-14,1,Arrived a week late and the box was crushed.\n"
    "R2,Jacket,Marco Rossi,2026-03-20,1,\"Great, another week of waiting. Loved it.\"\n"
)

EXTRACTIONS = {
    "Arrived a week late": [
        {"kind": "problem", "topic": "late delivery", "quote": "Arrived a week late", "unsure": False},
        {"kind": "problem", "topic": "damaged box", "quote": "the box was crushed", "unsure": False},
    ],
    "Loved it": [{"kind": "strength", "topic": "waiting", "quote": "Loved it", "unsure": True}],
}


def _reply(payload, usage=(100, 20)):
    text = json.dumps(payload)
    return SimpleNamespace(
        output=[SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text=text)])],
        usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1]),
    )


class PipelineModel:
    """Answers by step (the name of the requested answer format) and records which steps were called."""

    def __init__(self):
        self.responses = self
        self.steps = []

    def create(self, **request):
        step = request["text"]["format"]["name"]
        self.steps.append(step)
        if step == "review_insights":
            items = next(items for marker, items in EXTRACTIONS.items() if marker in request["input"])
            return _reply({"items": items})
        if step == "vote":
            return _reply({"answer": "problem"})
        if step == "themes":
            # Problems after the vote: 1. late delivery, 2. damaged box, 3. waiting.
            return _reply({"themes": [{"name": "Delivery", "topics": [1, 3]}, {"name": "Damaged box", "topics": [2]}]})
        if step == "report":
            return _reply({"blocks": [{"type": "heading", "text": "Delivery comes first", "page": "issues", **{f: None for f in (
                "title", "label", "review_ids", "themes", "source", "x", "y", "series", "value", "values")}}]})
        raise AssertionError(f"unexpected step {step}")
