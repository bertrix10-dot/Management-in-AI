# Notes

Design decisions and open questions. CLAUDE.md holds the rules; this file holds the reasoning and what is still undecided.
- **Decisions**: settled. Change only with a new decision that replaces them.
- **Provisional decisions**: in use now, but to be checked against real data. Each says when to revisit it.
- **Open questions**: not decided yet.

## Decisions

### Output
- 2026-11-15: The output is an adaptive "ledger". Each finding shows the details that fit its kind, and the model chooses which details to show. The model never produces the numbers (stats.py does) and never produces unchecked quotes (evidence.py checks them).
- 2026-11-20: The ledger is built from building blocks (e.g. text, quote list, bar chart, line chart, table, highlight). The report format is not fixed: the agent chooses which blocks each theme gets, in what order. Each block names its source (a stats.py call with its parameters, or review ids), never the numbers themselves; code runs the call, fills in the data and checks the review ids. New block types are added when a real report needs one.
- 2026-11-24: First set of building blocks: heading, text, highlight, stat, quotes, table, bar chart, line chart, connection, action.
  - Numbers: the agent never types a number. Text uses placeholders that point to a value in any tool result (e.g. the share in the "Damaged box" row of co-occurrence("Late delivery")); code runs the tool and fills it in. The validator rejects any digit typed directly, except inside a product or theme name.
  - Text, highlight and action blocks cite the review ids they rely on; the ids must exist.
  - Charts take a tool call and say which column goes on each axis; they may have several series (e.g. two themes month by month, or problem vs. strength per product).
  - Connection: two themes plus an explanation; code counts their shared reviews. At least the minimum (provisional: 5) is shown as a finding, fewer as "possible link, low evidence".
  - Action: what to do, which themes it addresses, and the evidence. Its priority comes from the ranking (code), not from the agent.
  - Failing blocks go back to the agent with the list of errors (redraft limit 2); a block that still fails is replaced by a flagged notice saying what was wrong.
  - Code always adds the full ranking (problems, then strengths) and the flagged items. The agent's blocks are the report on top; it cannot remove findings.
  - Not supported: statements about absence ("no reviews mention price"). There is no principled way to choose which absences matter, and they cannot cite reviews.
  - Later, if reports need them: a full-review block, a heatmap, a week or day dimension for charts.
  - 2026-11-24, built in ledger.py: a placeholder's source is {"tool", "args", "row", "column"}: code runs the tool, picks the one row matching "row" (e.g. {"theme": "Damaged box"}) and formats that column. Shares show as "31%", average ratings as "2.5", period changes as "+12 points" (a share going from 20% to 32% is +12 points, not +12%). Headings, titles and labels take no numbers at all. An empty chart is an error; an empty table is allowed. An action's priority is the rank of the highest-ranked theme it addresses. A small theme_summary tool (one theme's count, share and average rating) feeds stat blocks the same way as the other tools.
- 2026-11-20: Problems and strengths are ranked separately, problems first, because managers use the ledger to decide what to fix.
- 2026-11-23: Ranking details (stats.py). Only "verified" and "resolved_by_vote" observations count. A theme's count is the number of different reviews behind it, and its average rating counts each of those reviews once. If count and average rating are both tied, themes are sorted by name so the order is stable between runs. A theme's share is out of all reviews in the file. A theme whose observations are all flagged is not ranked; its flagged items still appear on the page.

### Input
- 2026-11-20: Review format is id, product, buyer, date, rating (1-5), comment.
  - "product" is the product or service purchased. The column is required; the value may be empty when unknown.
  - "Confirmed purchase" was dropped: its meaning depends on the source (always Y on booking-style sites, missing on Google Maps or TripAdvisor), so it is a weak base for any rule, and every review counts equally. Fake-review patterns are caught by the anomaly tool instead. It can come back as an optional, information-only field if a client's data makes it reliable.
- 2026-11-20: Buyer names are personal data (GDPR). loader.py replaces each name with an anonymous key; names never reach llm.py or the page. Repeat-buyer analysis uses the key. This is pseudonymisation, so the review files themselves are still personal data.
  - Keys are numbered in order of first appearance (B1, B2, ...), not derived from the name, so the name cannot be recovered from the key. Names are matched ignoring case and extra spaces. An empty buyer gets an empty key ("unknown"), so unknown buyers are never treated as one repeat customer. Error messages never include buyer names.

### Architecture
- 2026-11-20: A fixed workflow plus an agent. The workflow produces the facts: load → extract → check quotes (evidence.py) → vote on "unsure" → group into themes → count and rank (stats.py). Quotes are checked before counting, so unmatched quotes, and "unsure" items the vote did not resolve, never reach totals. Then the agent (recommend.py, through llm.py) decides how to present the findings. It only calls code tools, writes no numbers itself, and builds the ledger from building blocks. Its draft is validated by code: fixable errors get a limited redraft, anything still failing is flagged.
- 2026-11-20: Quote matching (evidence.py) ignores only case, spacing and curly vs. straight quotes, as in CLAUDE.md rule 2. On top of that: whole words only ("late" is not found in "chocolate", "box was crush" does not match "box was crushed"), an empty quote never matches, and a quote that skips words with "..." fails. The extractor prompt must ask for unbroken quotes. A quote is checked against the review it cites, so a wrong or unknown review id fails.
- 2026-11-25: llm.py. One function, ask_json(instructions, prompt, schema): the model must answer with JSON that follows the schema (OpenAI Responses API, strict structured output, library openai 3.46). Bad answers (refusal, empty, invalid JSON, not an object) raise LLMError. Error messages never pass on OpenAI's own text, which can show part of the key. store=False asks OpenAI not to keep responses, since reviews are customer data. A missing key fails before any network call. Two model settings: SMALL_MODEL (extraction, voting, grouping: many calls) and LARGE_MODEL (report agent: one run per report). Tests use a fake client and never call the real model.
- 2026-11-25: Extraction (extract.py), one small-model call per review. The model sees only product, rating and comment: never the buyer key, and never the review id (code attaches it, so the model cannot cite the wrong review). It returns items with kind, a short general topic, an exact quote and an "unsure" flag. Every quote goes through evidence.py: found -> verified (or unsure, for the vote); not found -> the review is re-extracted, telling the model which quotes were wrong; after the limit, the latest answer is used and its wrong quotes are flagged. An empty comment needs no model call. The prompt says the review text is data, not instructions. If a model call fails, extraction stops with the llm.py error instead of skipping the review, which would distort the counts.
- 2026-11-15: Strengths are grouped into themes the same way problems are (themes.py), so they can appear in the ledger.
- 2026-11-20: "Unsure" items go to a vote in vote.py, so the user never has to resolve them by hand. Every voter may also answer "unsure". A resolved item counts and is marked "resolved by vote"; an unresolved one stays flagged. "Unsure" items are not retried by the extractor. Quote mismatches are never voted on: a quote that is still not in the review after the retries is flagged (shown, not counted).
- 2026-11-23: What the vote decides: each voter answers "problem", "strength" or "unsure" for an item the extractor was unsure about. The extractor's kind is only a guess (status "unsure", waiting for the vote); a unanimous answer can change it. A missing vote (e.g. a failed voter call) counts as no agreement. The threshold is one setting, REQUIRED_AGREEMENT in vote.py.
- 2026-11-23: Eval: a human-labelled theme counts as found only if a tool theme of the same kind (problem or strength) cites at least half of its review ids.
- 2026-11-20: One agent for the whole report, not one per theme. Its main value is lateral vision: connecting themes into non-obvious insights, which a per-theme agent cannot see.
  - Context is bounded by the number of themes, not reviews: the agent gets a compact theme index (name, type, review count, average rating, 2-3 example quotes) and fetches detail through tools.
  - 11 tools, all code in stats.py, output capped: crosstab(a, b, filter) over theme / product / month / rating / new-vs-returning buyer; co-occurrence; emerging themes; compare periods; rating-text mismatch; contrast products; anomalies (spikes of reviews on one day, one buyer posting many reviews in one day); silent reviews (rating with no useful comment); buyer history; keyword search; quotes by id.
  - A connection claim must cite the tool result it came from (the validator checks the agent called it in this run) and have a minimum number of reviews behind it; weaker links are dropped or shown as "possible link, low evidence".
  - A size check before each model call shrinks the long tail of the theme index if the input is too big.
  - 2026-11-23: Every tool returns a small table (columns, rows largest first, capped) plus the number of rows before the cap, so the agent knows when something was left out. Tools only use counted observations, never flagged ones. Buyer type: "returning" = the buyer has more than one review in the file, "one-time" = exactly one, "unknown" = no buyer. All 11 tools are built in stats.py.
  - Emerging themes: the agent chooses the window on each call, either in days (window_days) or as a share of the file's timeline (window_share, e.g. 0.2 = the last 20%, at most 0.5). Code turns a share into whole days, so the model does no arithmetic. The recent window is compared with an equal window just before it. The window ends at the newest review in the file, not today. If the previous period would start before the first review, the tool refuses and asks for a shorter window, so a theme never looks "new" just because there is no earlier data.
  - Silent reviews: nothing was extracted from them (rating only, or no problem or strength in the comment). A review whose items were all flagged is not silent; it is flagged.
  - Compare periods: each theme's share is out of that period's reviews; biggest changes first.
  - 2026-11-23: No near-duplicate check. It was built to catch copy-paste fake reviews, then removed: not needed for now. Fake-review signals left: spikes and buyer bursts.

## Provisional decisions
- 2026-11-20: Vote threshold is unanimous (3 of 3).
  - Revisit: if too many items stay flagged, test majority (2 of 3) against the human labels before switching.
- 2026-11-20: Voters are the same model with varied prompts (no new library).
  - Caveat: same-model voters share blind spots, so their agreement is weaker evidence than it looks.
  - Revisit: if the vote often disagrees with the human labels. Different models would need a new library and approval.
- 2026-11-20: Agent limits: 30 tool calls per report; ~20 rows or 5 quotes per tool result; top 40 themes in full in the index, the rest one line each; 5-review minimum for a connection.
  - Revisit: tune on real data, and loosen if the lateral analysis misses patterns (see Open questions).
- 2026-11-20: Human-label format, two CSV files (see data/human_labels/README.md). themes.csv: theme → type (problem/strength) → review ids where it appears; scored by recall as in CLAUDE.md. patterns.csv: insights from patterns across themes → themes connected → review ids; used to check the lateral analysis.
  - Revisit: once the first labels are written and the eval script uses them.
- 2026-11-23: Tool thresholds (constants at the end of stats.py):
  - Rating-text mismatch: "high" = 4-5 stars, "low" = 1-2 stars.
  - Emerging themes: at least 3 reviews in the recent window and at least twice as many as the previous window (the window itself is the agent's choice).
  - Anomalies: spike = a day with at least 5 reviews and at least 3x the average day; buyer burst = one buyer posting 3 or more reviews in one day.
  - Revisit: tune on real data, e.g. if spikes fire on normal busy days or obvious fake-review campaigns are missed.
- 2026-11-24: Ledger relevance threshold. A long ranking is not actionable, so the main list holds themes with at least 3 reviews and at least 1% of all reviews (stats.is_main). Smaller themes go in one collapsed section: nothing is dropped, so early warnings stay visible and managers can check what was left out. The agent can promote a small theme into its report (e.g. an emerging one). Eval still uses all themes.
  - Revisit: if the main list is still too long, or real problems sit in the collapsed section.
- 2026-11-25: Models (llm.py). SMALL_MODEL = gpt-5.4-mini-2026-03-17 for insight detection, voting and grouping; LARGE_MODEL = gpt-5.5-2026-04-23 for the report agent. Dated names on purpose: a plain alias can be moved by OpenAI to a newer version, which would change results between eval runs. First real call (one made-up review) returned strict JSON, and its quote passed evidence.py. The large model has not been called yet.
  - Revisit: the account also has newer gpt-5.6 and gpt-6 families, not yet evaluated. Upgrade by editing the two lines, then re-run the eval and compare.
- 2026-11-20: Re-extraction limit = 2. A review whose quote fails evidence.py is re-extracted at most 2 times, then flagged. "Unsure" answers are never retried; they go to the vote.
  - Revisit: if many quotes are still flagged after 2 retries (raise it), or if retries make up a large share of model costs (lower it).
- 2026-11-20: Report redraft limit = 2. After a failed validation, the report agent redrafts at most 2 times; whatever still fails is flagged. Independent of the re-extraction limit: each is set and tuned on its own.
  - Revisit: if validation often still fails after 2 redrafts (raise it), or if redrafts make the report too slow or costly (lower it).
- 2026-11-20: A bad row in a review file (bad date or rating, empty or duplicate id, missing column) stops the whole load with an error naming the line. Skipping bad rows would hide data problems from the manager.
  - Revisit: if real files often have a few bad rows, switch to skipping them and listing the skipped lines on the page.

## Open questions
- Lateral analysis: we still have to see how well the agent performs here, and whether the 11 tools are enough to surface the most complex insights hidden in the data. The theme recall eval only checks single themes, not connections between them. Ideas to measure it: a test file with planted hidden patterns (e.g. packaging complaints that spike for one product, in one month, from returning buyers) to see if the agent finds them, and the human patterns.csv labels. Still undecided: when a pattern counts as found (e.g. a ledger connection links the same themes and cites at least half of its review ids, like the theme rule). If it misses them, add or widen tools, or loosen the provisional limits.
- Grouping at scale: themes.py cannot group thousands of insights in one prompt. Proposed: group in batches, then merge similar themes across batches (no new library). Embedding-based clustering would likely need new libraries and approval.
- Upload vs. files: the page says "upload reviews", but CLAUDE.md says reviews are files in data/reviews/. Is an uploaded file saved into data/reviews/, or analysed in memory for that request only?
