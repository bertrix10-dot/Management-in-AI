# CLAUDE.md

## What this is
A tool that reads a business's customer reviews, finds recurring problems and strengths, and suggests actions, with every finding linked to the reviews behind it.
Users: business managers who need to decide what to fix first, and who must be able to check every claim.
Done by 26 Nov: upload a review file, see themes ranked by number of different reviews (ties: lower average rating first) with clickable evidence, "unsure" cases flagged, recommendations citing review ids, and eval/compare_to_humans.py showing at least 80% recall against human labels, where a human issue counts as found if a tool theme cites at least half of its review ids.

## How to run it
Windows (macOS/Linux in brackets):
```
python -m venv .venv
.venv\Scripts\activate            (source .venv/bin/activate)
pip install -r requirements.txt
uvicorn backend.main:app --reload
pytest
```
Page: http://127.0.0.1:8000 · Health check: http://127.0.0.1:8000/health returns {"ok": true}.
One process serves both the page and the API on port 8000. Keep it that way.

## Where things live
- backend/main.py: FastAPI app, the API routes and the static frontend. The only entry point.
- backend/llm.py: the ONLY file that calls the model. Every other module goes through it.
- backend/loader.py, extract.py, themes.py, recommend.py: the pipeline, in that order.
- backend/evidence.py: checks that each quote appears word for word in the review it cites.
- backend/stats.py: every count, percentage and ranking, computed in Python.
- frontend/: plain HTML, CSS and JavaScript. No framework, no build step.
- data/reviews/: review files to analyse. data/human_labels/: human-found issues, used for evaluation.
- eval/: scripts that measure the tool against the human labels.
- tests/: every backend feature starts here with a failing pytest test. Frontend changes are checked by hand in the browser; report what you clicked and saw.

## How to behave
1. Never let the model count, add or compute percentages. It returns structured items, and stats.py does the arithmetic.
2. Every finding carries a review id and an exact quote. A finding is flagged if the model said "unsure" or evidence.py cannot match the quote (ignoring case, spacing and curly vs. straight quotes). The page shows flagged findings, but they don't count in totals or rankings.
3. "unsure" is always an allowed model answer. Pass it to the page as a flag; never force a guess.
4. State your assumptions and your plan before editing. If the request is ambiguous, ask.
5. Make the smallest change that works, and touch only the files the task needs.
6. Write or update the test first, see it fail, then write the code.
7. When done, say how you verified it: the command you ran and what it printed.
8. Record design decisions and open questions in NOTES.md, not in this file.

## What not to do
- No new frameworks or libraries beyond requirements.txt without asking first.
- No database. Reviews are files in data/, and results are computed per request.
- No features nobody asked for: no login, no user accounts, no second server.
- Never call the model outside backend/llm.py.
- Never edit or delete a test to make it pass. Fix the code, or explain why the test is wrong.
- Never read, print or commit .env, and never ask for the API key.

## Mistakes we have seen
<!-- One line per mistake, added each time Claude gets something wrong. -->
