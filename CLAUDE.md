# CLAUDE.md

## What this is
A tool that reads a business's customer reviews, finds recurring problems and strengths, and suggests actions, with every finding linked to the reviews behind it.
The input is the customer reviews (id, product: the product or service purchased, buyer, date, rating 1-5, comment), and the output is a custom ledger displaying all the findings in a clear and actionable manner. Main findings are shown in full; small ones are collapsed, never dropped (threshold provisional, see NOTES.md).
Upload: CSV only. Google JSON, photos and PDFs are a next step, not to be built now. Uploaded files are analysed for that request only and never kept; a temporary file, if used, is deleted straight after.
The ledger adapts to each finding: different kinds of findings need different details shown, and the model (through backend/llm.py) chooses which ones. It only chooses what to show; every number comes from stats.py and every quote must pass evidence.py.
Users: business managers who need to decide what to fix first, and who must be able to check every claim.
Ranking: problems and strengths are ranked separately, problems shown first. Within each, themes are ranked by a score that mixes how much lower (or higher) their reviews are rated than the other reviews with how common they are (stats.py: gap, pulled towards 0 for small themes, × √share; see NOTES.md); ties go to more different reviews, then the lower average rating. Cards show the gap as "Impact on rating". Actions are ordered by code, by the rank of the highest-ranked theme each one addresses (problems before strengths); the model never orders them.
Success: eval/compare_to_humans.py shows at least 80% recall against the human labels. A human-labelled theme counts as found if a tool theme cites at least half of its review ids.

## How to run it
Windows (macOS/Linux in brackets):
```
python -m venv .venv
.venv\Scripts\activate            (source .venv/bin/activate)
pip install -r requirements.txt
uvicorn backend.main:app --reload
pytest
python -m eval.compare_to_humans JACKETOWN     (Test A: one score per product; calls the real model: costs money; ask first)
```
Page: http://127.0.0.1:8000 · Health check: http://127.0.0.1:8000/health returns {"ok": true}.
One process serves both the page and the API on port 8000. Keep it that way.

## Where things live
- backend/main.py: FastAPI app, the API routes and the static frontend. The only entry point.
- backend/llm.py: the ONLY file that calls the model. Every other module goes through it.
- backend/main.py: also the upload address, POST /api/analyze?filename=<name>.csv with the file as the request body: converter.py, then pipeline.py, then the page data.
- backend/converter.py: turns an uploaded CSV in any common layout into the 6 columns, in code (no AI); skips unreadable rows with a reason. Uploads are read in memory, never saved.
- backend/pipeline.py: runs the whole pipeline for one set of reviews; used by the upload address and by eval/.
- The pipeline, in order: loader.py → extract.py → evidence.py → vote.py → themes.py → stats.py → recommend.py → ledger.py.
- backend/evidence.py: checks that each quote appears word for word in the review it cites. Runs right after extract.py, before anything is voted on or counted.
- backend/vote.py: sends each "unsure" item to 3 voters through llm.py; only a unanimous answer resolves it.
- backend/recommend.py: the report agent. One run over all themes: it reads a compact theme index, calls stats.py tools for detail, and returns ledger building blocks that name their sources.
- backend/stats.py: every count, percentage and ranking, computed in Python, plus the analysis tools the report agent calls.
- backend/ledger.py: checks the report agent's building blocks, fills every number from stats.py, and builds the page data, always with the full ranking and the flagged items. No model calls.
- frontend/: plain HTML, CSS and JavaScript. No framework, no build step. Five pages: Home, Issues, Strengths, Correlations & trends, Recommended actions (ids issues, strengths, patterns, actions).
- data/reviews/: review files to analyse. data/human_labels/: human-found themes and cross-theme patterns, used for evaluation.
- eval/: scripts that measure the tool against the human labels.
- tests/: every backend feature starts here with a failing pytest test. Frontend changes are checked by hand in the browser; report what you clicked and saw.

## How to behave
1. Never let the model count, add or compute percentages. It returns structured items, and stats.py does the arithmetic.
2. Every finding carries a review id and an exact quote. A finding is flagged if evidence.py cannot match the quote (ignoring case, spacing and curly vs. straight quotes), or if the model said "unsure" and the vote did not resolve it. Flagged findings don't count in totals or rankings and are not shown on the page; the page data still lists them. Findings resolved by vote do count; the page does not mark them as resolved by vote (the data still records which they are).
3. "unsure" is always an allowed answer, for the extractor and for every voter; never force a guess. An "unsure" item goes to 3 voters (backend/vote.py) and is resolved only if all 3 give the same answer; otherwise it stays flagged. The threshold and voter setup are provisional (see NOTES.md).
4. State your assumptions and your plan before editing. If the request is ambiguous, ask.
5. Make the smallest change that works, and touch only the files the task needs.
6. Write or update the test first, see it fail, then write the code.
7. When done, say how you verified it: the command you ran and what it printed.
8. Record design decisions and open questions in NOTES.md, not in this file.

## What not to do
- No new frameworks or libraries beyond requirements.txt without asking first.
- No database. Reviews are files in data/ or arrive as uploads, and results are computed per request.
- No features nobody asked for: no login, no user accounts, no second server.
- Never call the model outside backend/llm.py.
- Never send buyer names to the model or show them on the page. loader.py replaces each name with an anonymous buyer key.
- Never hard-code analysis on the page. The page draws the report agent's blocks as they come (the adaptive ledger). The only fixed parts are the ones code always adds: the ranking, smaller themes and totals. Review evidence is not shown on the page: clicking a card or insight opens the reviews and quotes behind it.
- Never edit or delete a test to make it pass. Fix the code, or explain why the test is wrong.
- Never read, print or commit .env, and never ask for the API key.

## Mistakes we have seen
<!-- One line per mistake, added each time Claude gets something wrong. -->
- 2026-11-30: the page connection was built twice, by two people at the same time, and had to be merged by hand. Before working on shared files, pull and check teammates' latest commits and NOTES.md owners; frontend/ is Ethan's.
