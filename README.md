# Customer Review Analyzer

A tool that analyses a business's customer reviews, identifies strengths and recurring problems, and suggests practical improvements. Each conclusion links to the reviews that support it, and uncertain cases are flagged for human review.

## Theory

We believe business managers will make better strategic decisions by identifying recurring customer problems and prioritising actionable improvements, because LLMs are strong at analysing large volumes of unstructured text and identifying patterns.

This breaks if the AI generates inaccurate conclusions, misinterprets reviews, or provides unsupported recommendations, so we link every finding to its supporting reviews, use code to verify numerical results, and flag uncertain cases for human review.

We would know it works if the system correctly identifies at least 80% of the main issues found by human reviewers and provides verifiable evidence for every recommendation.

## How to run

You need Python 3.13 or newer (tested with Python 3.14 on Windows) and an OpenAI API key for the parts that use the AI model. Run every command from the project folder (the one with this README).

**1. Create an environment and install the libraries** (exact versions are pinned in `requirements.txt`):

```
python -m venv .venv
.venv\Scripts\activate                      (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

If PowerShell refuses to run `activate`, skip it and put `.venv\Scripts\python -m` in front of the commands below instead, e.g. `.venv\Scripts\python -m pytest`.

**2. Add your API key.** Copy `.env.example` to a new file called `.env`, open `.env` and make sure it has the line `OPENAI_API_KEY=` followed by your own key (no quotes, no spaces). `.env` is ignored by git: never commit it or share it. The tests and the page do not need a key; only real analyses do.

```
copy .env.example .env                      (macOS/Linux: cp .env.example .env)
```

**3. Run the tests.** They use a fake AI model, so they need no key and cost nothing.

```
python -m pytest
```

**4. Start the page.**

```
python -m uvicorn backend.main:app --reload
```

Then open http://127.0.0.1:8000. A health check is at http://127.0.0.1:8000/health and answers `{"ok": true}`. Stop the server with Ctrl+C.

**5. Score the tool against the human labels ("Test A").** This runs the real AI model, so it needs the key and **costs money** (a small amount for the review files in `data/`; the command prints the tokens it used, which you can check against OpenAI's prices).

```
python -m eval.compare_to_humans JACKETOWN                  (both JACKETOWN products, one score each)
python -m eval.compare_to_humans Udreamer --product turntable_builtin_speakers
```

It prints the recall for each product (the share of the themes a human found that the tool also found; the target is 80%), the themes found and missed, and the tokens used.

### What works and what does not yet

- Works: the full analysis from a review file to the ledger data (reading, finding problems and strengths with checked quotes, voting on unsure items, grouping into themes, counting and ranking in code, the report agent, the checks on every number and quote), the scoring against human labels, and the tests.
- Built in the backend: the upload address. `POST /api/analyze?filename=reviews.csv` with the CSV file as the request body converts it (common column names and date formats; unreadable rows are skipped with a reason), runs the analysis and answers with the page data. The file is never saved. It answers when the analysis is finished, which can take a few minutes, and it uses the API key, so it costs money.
- Not connected yet: the page still shows its layout with placeholder text. The upload box reads a file in the browser, but does not send it to the upload address yet, so the page does not show real results.

More detail: `CLAUDE.md` (project rules and where things live) and `NOTES.md` (design decisions and open questions).
