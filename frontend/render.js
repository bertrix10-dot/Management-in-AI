// Draws the backend's answer into the pages: ranking cards, the report agent's blocks (evidence behind a click),
// pattern and action cards, and the Home summaries.
// Every number, label and order comes from the backend. The only arithmetic here is geometry: bar lengths and
// line positions in the charts. All text is inserted as plain text, never as HTML.

let reviews = {}; // the cited reviews by id: { product, date, rating, comment }
let rankingByTheme = {}; // the ranked topics by name, for an action's "Aimed at" lines
let evidence = {}; // each review's counted quotes by theme: [{ theme, quote }] (backend: ledger._evidence)

// --- Small helpers -------------------------------------------------------------------------------

function el(tag, className = "", text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const byId = (id) => document.getElementById(id);
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

// "2026-08-02" -> "02-08-2026" and "2026-08" -> "08-2026". Only for text written by code, never review words.
function formatDates(text) {
  return String(text)
    .replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, "$3-$2-$1")
    .replace(/\b(\d{4})-(\d{2})\b/g, "$2-$1");
}

const isDate = (value) => /^\d{4}-\d{2}(-\d{2})?$/.test(String(value));
const formatValue = (value) => (isDate(value) ? formatDates(value) : String(value));

// A sentence from the report: only the values code filled into it are reformatted, and only if they are dates.
function reportText(text, numbers = []) {
  return numbers
    .map((n) => n.value)
    .filter(isDate)
    .sort((a, b) => b.length - a.length)
    .reduce((out, value) => out.split(value).join(formatDates(value)), text);
}

// --- Reviews and quotes --------------------------------------------------------------------------

// The same rules as backend/evidence.py: ignore case, spacing and curly vs. straight quotes; whole words only.
const QUOTE_STYLES = { "‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"', "‟": '"' };
const WORD_CHARACTER = /[\p{L}\p{N}_]/u;

// The simplified text, and for each of its characters the position it came from in the original.
function simplify(text) {
  let out = "";
  const from = [];
  let space = false;
  for (let i = 0; i < text.length; i++) {
    if (/\s/.test(text[i])) {
      space = out.length > 0;
      continue;
    }
    if (space) {
      out += " ";
      from.push(i - 1);
      space = false;
    }
    for (const character of (QUOTE_STYLES[text[i]] || text[i]).toLowerCase().split("")) {
      out += character;
      from.push(i);
    }
  }
  return { out, from };
}

// Where a quote sits in a review, as [start, end], or null if it is not there word for word.
function findQuote(text, quote) {
  const haystack = simplify(text);
  const needle = simplify(quote).out;
  if (!needle) return null;
  for (let at = haystack.out.indexOf(needle); at !== -1; at = haystack.out.indexOf(needle, at + 1)) {
    const before = haystack.out[at - 1] || "";
    const after = haystack.out[at + needle.length] || "";
    const startsClean = !WORD_CHARACTER.test(needle[0]) || !WORD_CHARACTER.test(before);
    const endsClean = !WORD_CHARACTER.test(needle[needle.length - 1]) || !WORD_CHARACTER.test(after);
    if (startsClean && endsClean) return [haystack.from[at], haystack.from[at + needle.length - 1] + 1];
  }
  return null;
}

// Puts a review's text into "target" with the quotes highlighted. Returns the quotes it could not find.
function addMarkedText(target, text, quotes, markClass) {
  const missing = [];
  const ranges = [];
  quotes.forEach((quote) => {
    const range = findQuote(text, quote);
    if (range) ranges.push(range);
    else missing.push(quote);
  });
  ranges.sort((a, b) => a[0] - b[0]);
  let done = 0;
  ranges.forEach(([start, end]) => {
    if (end <= done) return;
    const from = Math.max(start, done);
    target.append(text.slice(done, from), el("mark", markClass, text.slice(from, end)));
    done = end;
  });
  target.append(text.slice(done));
  return missing;
}

// A review id. Clicking it shows the review, with the given quotes highlighted.
function reviewLink(id, quotes = []) {
  if (!reviews[id]) return el("span", "ref", `Review ${id}`);
  const button = el("button", "ref review-id", `Review ${id}`);
  button.type = "button";
  button.addEventListener("click", () => showReview(id, quotes));
  return button;
}

function showReview(id, quotes) {
  const review = reviews[id];
  byId("review-popup-title").textContent = `Review ${id}`;
  byId("review-popup-about").textContent = [review.product, formatDates(review.date), `${review.rating} out of 5`]
    .filter(Boolean)
    .join(" · ");
  const text = byId("review-popup-text");
  text.replaceChildren();
  if (review.comment) addMarkedText(text, review.comment, quotes, "mark-quote");
  else text.textContent = "No comment: this review has a rating only.";
  byId("review-popup").showModal();
}

// --- Evidence: not shown on the page; clicking a card lists the reviews behind it ---------------------

// The reviews behind a card, each in full with its quotes marked. "themes": whose quotes to mark (null: all of
// the review's counted quotes); "extra": quotes the block itself carries ({ review_id, quote }).
function showEvidence(title, ids, themes = null, extra = []) {
  const known = [...new Set(ids)].filter((id) => reviews[id]);
  byId("evidence-popup-title").textContent = title;
  byId("evidence-popup-about").textContent = plural(known.length, "review");
  byId("evidence-popup-about").classList.remove("action-lead");
  byId("evidence-popup-body").replaceChildren();
  byId("evidence-popup-list").replaceChildren(
    ...known.map((id) => {
      const review = reviews[id];
      const quotes = [
        ...(evidence[id] || []).filter((q) => !themes || themes.includes(q.theme)).map((q) => q.quote),
        ...extra.filter((q) => q.review_id === id).map((q) => q.quote),
      ];
      const item = el("li", "evidence-review");
      const about = [`Review ${id}`, review.product, formatDates(review.date), `${review.rating} out of 5`];
      item.append(el("p", "review-about", about.filter(Boolean).join(" · ")));
      const text = el("p", "review-text");
      if (review.comment) {
        const missing = addMarkedText(text, review.comment, [...new Set(quotes)], "mark-quote");
        missing.forEach((quote) => text.append(" ", el("mark", "mark-quote", `“${quote}”`)));
      } else {
        text.textContent = "No comment: this review has a rating only.";
      }
      item.append(text);
      return item;
    }),
  );
  const popup = byId("evidence-popup");
  if (!popup.open) popup.showModal();
  popup.scrollTop = 0;
}

// The 6th bubble: the smaller topics, each opening its own reviews in the same pop-up.
function showTopicList(entries) {
  byId("evidence-popup-title").textContent = `${entries.length} more ${entries.length === 1 ? "topic" : "topics"}`;
  byId("evidence-popup-about").textContent = "Mentioned in fewer reviews, or less linked to the ratings.";
  byId("evidence-popup-about").classList.remove("action-lead");
  byId("evidence-popup-body").replaceChildren();
  byId("evidence-popup-list").replaceChildren(
    ...entries.map((entry) => {
      const item = el("li", "topic-item");
      const button = el("button", "topic-button");
      button.type = "button";
      button.append(el("strong", "", entry.theme), el("span", "", plural(entry.review_count, "review")));
      button.addEventListener("click", () => showEvidence(entry.theme, entry.review_ids, [entry.theme]));
      item.append(button);
      return item;
    }),
  );
  const popup = byId("evidence-popup");
  if (!popup.open) popup.showModal();
  popup.scrollTop = 0;
}

// "+ N more topics": a small button under the matrix that lists the smaller topics.
function moreTopicsButton(entries, page) {
  const button = el("button", "more-topics", `+ ${entries.length} more ${entries.length === 1 ? "topic" : "topics"}`);
  button.type = "button";
  button.id = `${page}-more`;
  button.setAttribute("aria-haspopup", "dialog");
  button.addEventListener("click", () => showTopicList(entries));
  return button;
}

// A click on the darkened background around a pop-up closes it (Esc already does). Only a click on the backdrop
// itself counts: a click inside, or a button pressed with the keyboard, never closes it.
["evidence-popup", "review-popup"].forEach((id) => {
  const popup = byId(id);
  popup.addEventListener("click", (event) => {
    if (event.target !== popup) return;
    const box = popup.getBoundingClientRect();
    const inside =
      event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
    if (!inside) popup.close();
  });
});

// Makes a card open its evidence: by mouse, or by keyboard (Tab to the card, then Enter or Space).
// No visible hint on the card: only the pointer and a shadow on hover.
function openEvidenceOnClick(card, title, ids, themes = null, extra = []) {
  if (!ids.some((id) => reviews[id])) return card;
  return openOnClick(card, () => showEvidence(title, ids, themes, extra));
}

function openOnClick(card, open) {
  card.classList.add("has-evidence");
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.setAttribute("aria-haspopup", "dialog");
  card.addEventListener("click", (event) => {
    if (!event.target.closest("button, a, summary")) open();
  });
  card.addEventListener("keydown", (event) => {
    if (event.target === card && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      open();
    }
  });
  return card;
}

// --- What each number means ----------------------------------------------------------------------

// "17% = share of reviews that mention Damaged items". The backend writes the words from how it computed the number.
const meaningText = (n) => `${formatValue(n.value)} = ${formatDates(n.meaning)}`;

function addNumbersNote(target, numbers = []) {
  if (!numbers.length) return;
  const list = el("ul", "covers");
  numbers.forEach((n) => list.append(el("li", "", meaningText(n))));
  target.append(list);
}

// --- Tables --------------------------------------------------------------------------------------

const COLUMN_NAMES = {
  theme: "Theme", kind: "Type", review_count: "Reviews", share: "Share", average_rating: "Average rating",
  reviews: "Reviews", product: "Product", month: "Month", rating: "Rating", buyer_type: "Buyer type",
  shared_reviews: "Reviews in common", review_id: "Review", snippet: "Words from the review", quote: "Quote",
  reviews_a: "Reviews, first period", share_a: "Share, first period", reviews_b: "Reviews, second period",
  share_b: "Share, second period", change: "Change", problem_reviews: "Problem reviews",
  strength_reviews: "Strength reviews", silent_reviews: "Reviews with nothing mentioned", buyer: "Buyer",
  date: "Date", themes: "Themes", mismatched_reviews: "Unexpected ratings", theme_reviews: "Theme reviews",
  recent_reviews: "Recent reviews", previous_reviews: "Earlier reviews", first_seen: "First seen",
  anomaly: "Unusual pattern", review_ids: "Reviews", group: "Group", support: "Reviews",
  share_in_group: "Share in group", share_in_others: "Share in others", lift: "How much more common",
  chance: "Could be chance", grade: "Grade",
};
const ANOMALY_NAMES = { spike: "Many reviews on one day", buyer_burst: "One buyer, many reviews" };
const DATE_COLUMNS = ["date", "first_seen", "month"];
const columnName = (column) => COLUMN_NAMES[column] || column;

function tableCell(column, value) {
  const cell = el("td");
  if (column === "review_id") cell.append(reviewLink(value));
  else if (column === "review_ids") value.split(";").forEach((id) => cell.append(reviewLink(id.trim()), " "));
  else if (DATE_COLUMNS.includes(column) || column === "group") cell.textContent = formatDates(value);
  else if (column === "anomaly") cell.textContent = ANOMALY_NAMES[value] || value;
  else cell.textContent = value; // includes review words (snippets, quotes), shown exactly as written
  return cell;
}

function tableElement(headings, rows) {
  const wrap = el("div", "table-scroll");
  const table = el("table");
  const head = table.createTHead().insertRow();
  headings.forEach((heading) => head.append(el("th", "", heading)));
  const body = table.createTBody();
  rows.forEach((cells) => body.insertRow().append(...cells));
  wrap.append(table);
  return wrap;
}

function tableBlock(block) {
  const box = el("div", "block");
  box.append(el("h4", "block-title", block.title));
  if (!block.rows.length) {
    box.append(el("p", "table-note", "Nothing to list."));
    return box;
  }
  const rows = block.rows.map((row) => row.map((value, i) => tableCell(block.columns[i], value)));
  box.append(tableElement(block.columns.map(columnName), rows));
  if (block.total_rows > block.rows.length) {
    box.append(el("p", "table-note", `Only the first rows are shown. Rows in total: ${block.total_rows}.`));
  }
  return box;
}

// --- Charts --------------------------------------------------------------------------------------
// The text on a chart is the backend's labels. Numbers are used only to place bars and points.

const SERIES_COLOURS = 6;
const seriesClass = (index) => `series-${index % SERIES_COLOURS}`;
const xText = (block, x) =>
  block.x === "rating" ? `${x}★` : DATE_COLUMNS.includes(block.x) ? formatDates(x) : String(x);
const seriesText = (block, name) => (name === block.y ? columnName(name) : formatValue(name));

// For each series: x -> { y, label }.
function seriesValues(block) {
  return block.series.map(
    (series, i) => new Map(series.points.map(([x, y], j) => [x, { y, label: block.labels[i][j] }])),
  );
}

function xValues(block) {
  const xs = [...new Set(block.series.flatMap((series) => series.points.map(([x]) => x)))];
  // Star ratings run from 5 down to 1, also when the series cover different ratings.
  return block.x === "rating" ? xs.sort((a, b) => String(b).localeCompare(String(a))) : xs;
}

// The lowest and highest values drawn, always including zero.
function valueRange(block) {
  const all = block.series.flatMap((series) => series.points.map(([, y]) => y));
  const low = Math.min(0, ...all);
  const high = Math.max(0, ...all);
  return { low, span: high - low || 1 };
}

function chartFrame(block) {
  const box = el("div", "block chart");
  box.append(el("h4", "block-title", block.title));
  if (block.series.length > 1) {
    const legend = el("ul", "chart-legend");
    block.series.forEach((s, i) => legend.append(el("li", seriesClass(i), seriesText(block, s.name))));
    box.append(legend);
  }
  return box;
}

function barChart(block) {
  const box = chartFrame(block);
  const values = seriesValues(block);
  const { low, span } = valueRange(block);
  const zero = (-low / span) * 100;
  xValues(block).forEach((x) => {
    const group = el("div", "bar-group");
    const rows = el("div");
    values.forEach((series, i) => {
      const point = series.get(x);
      if (!point) return;
      const row = el("div", "bar-row");
      const track = el("div", "bar-track");
      const bar = el("span", `bar ${seriesClass(i)}`);
      bar.style.left = `${((Math.min(0, point.y) - low) / span) * 100}%`;
      bar.style.width = `${(Math.abs(point.y) / span) * 100}%`;
      track.append(bar);
      if (low < 0) {
        const line = el("span", "bar-zero");
        line.style.left = `${zero}%`;
        track.append(line);
      }
      row.append(track, el("strong", "bar-value", point.label));
      rows.append(row);
    });
    group.append(el("span", "bar-name", xText(block, x)), rows);
    box.append(group);
  });
  return box;
}

function shape(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, value));
  return node;
}

const PLOT_HEIGHT = 140;
const PLOT_PADDING = 8;
const LINE_LABELS = 8; // at most this many labels under a line chart; the table below it lists every value

function lineChart(block) {
  const box = chartFrame(block);
  const values = seriesValues(block);
  const xs = block.x === "rating" ? xValues(block) : xValues(block).sort((a, b) => String(a).localeCompare(String(b)));
  const { low, span } = valueRange(block);
  const across = (i) => `${((i + 0.5) / xs.length) * 100}%`;
  const down = (y) => PLOT_PADDING + (1 - (y - low) / span) * PLOT_HEIGHT;

  const plot = shape("svg", { class: "line-plot", height: PLOT_HEIGHT + 2 * PLOT_PADDING, role: "img", "aria-label": block.title });
  plot.append(shape("line", { class: "baseline", x1: "0%", x2: "100%", y1: down(0), y2: down(0) }));
  values.forEach((series, s) => {
    xs.forEach((x, i) => {
      const point = series.get(x);
      if (!point) return;
      const next = series.get(xs[i + 1]);
      if (next) {
        plot.append(shape("line", { class: `segment ${seriesClass(s)}`, x1: across(i), y1: down(point.y), x2: across(i + 1), y2: down(next.y) }));
      }
      const dot = shape("circle", { class: seriesClass(s), cx: across(i), cy: down(point.y), r: 3.5 });
      const hint = shape("title", {});
      hint.textContent = `${seriesText(block, block.series[s].name)}, ${xText(block, x)}: ${point.label}`;
      dot.append(hint);
      plot.append(dot);
    });
  });

  const axis = el("div", "line-x");
  axis.style.gridTemplateColumns = `repeat(${xs.length}, minmax(0, 1fr))`;
  const step = Math.ceil(xs.length / LINE_LABELS);
  // On narrow screens style.css hides every other label, so that they don't run into each other.
  xs.forEach((x, i) => axis.append(el("span", i % (2 * step) ? "every-other" : "", i % step === 0 ? xText(block, x) : "")));

  const rows = values.map((series, s) => [
    el("th", "", seriesText(block, block.series[s].name)),
    ...xs.map((x) => el("td", "", series.get(x)?.label ?? "")),
  ]);
  box.append(plot, axis, tableElement(["", ...xs.map((x) => xText(block, x))], rows));
  return box;
}

// A pie chart: the slices and their percentages come from the backend (top 4 and "Other", or all five star
// ratings); this only draws them.
const PIE_SIZE = 150;

function pieChart(block) {
  const box = el("div", "block chart block-pie");
  box.append(el("h4", "block-title", block.title));
  const centre = PIE_SIZE / 2;
  const radius = PIE_SIZE / 2 - 4;
  const plot = shape("svg", { class: "pie-plot", viewBox: `0 0 ${PIE_SIZE} ${PIE_SIZE}`, role: "img", "aria-label": block.title });
  const legend = el("ul", "chart-legend pie-legend");
  let angle = -Math.PI / 2;
  block.slices.forEach((slice, i) => {
    // Star ratings use one navy scale, 5★ deepest and 1★ lightest, so the split reads at a glance.
    const colour = block.x === "rating" ? `stars-${slice.label}` : slice.label === "Other" ? "series-5" : seriesClass(i);
    const part = slice.value / block.total;
    if (part >= 0.9999) {
      plot.append(shape("circle", { class: colour, cx: centre, cy: centre, r: radius }));
    } else if (part > 0) { // an empty slice (a star rating with no review) is only listed
      const end = angle + part * 2 * Math.PI;
      const from = [centre + radius * Math.cos(angle), centre + radius * Math.sin(angle)];
      const to = [centre + radius * Math.cos(end), centre + radius * Math.sin(end)];
      const large = part > 0.5 ? 1 : 0;
      plot.append(shape("path", { class: colour, d: `M ${centre} ${centre} L ${from} A ${radius} ${radius} 0 ${large} 1 ${to} Z` }));
      angle = end;
    }
    const name = block.x === "rating" ? `${slice.label}★` : formatDates(slice.label);
    legend.append(el("li", colour, `${name}: ${slice.share}`));
  });
  box.append(plot, legend, el("p", "covers", block.caption));
  return box;
}

// --- The report agent's blocks -------------------------------------------------------------------

function paragraphBlock(block) {
  const box = el("div", block.type === "highlight" ? "block block-highlight" : "block");
  box.append(el("p", "", reportText(block.text, block.numbers)));
  addNumbersNote(box, block.numbers);
  return openEvidenceOnClick(box, "Reviews behind this insight", block.review_ids);
}

// The number once, in one sentence written by the backend from the calculation.
function statBlock(block) {
  const box = el("div", "block block-stat");
  box.append(el("p", "stat-line", formatDates(block.sentence)));
  return box;
}

// A block of quotes is all evidence: the page shows only its title, and a click shows the quotes.
function quotesBlock(block) {
  const box = el("div", "block block-quotes");
  box.append(el("p", "", "What customers said"));
  return openEvidenceOnClick(box, "What customers said", block.quotes.map((q) => q.review_id), [], block.quotes);
}

// An insight: one bold sentence and the one chart or stat that shows it. The sentence is the chart's title, so
// the chart's own title, caption and value table are left out; the reviews behind it open with a click.
function insightBlock(block) {
  const box = el("div", "block block-insight");
  box.append(el("p", "insight-line", reportText(block.text, block.numbers)));
  const visual = drawBlock(block.visual);
  visual.classList.remove("block");
  visual.querySelectorAll(".block-title, .covers, .table-scroll").forEach((node) => node.remove());
  box.append(visual);
  if (block.visual.cut) box.append(el("p", "chart-cut", block.visual.cut)); // e.g. "Top 6 of 11"
  return openEvidenceOnClick(box, "Reviews behind this insight", block.review_ids);
}

function flaggedBlock(block) {
  const box = el("div", "block block-flagged");
  box.append(el("strong", "", "Needs checking"), el("p", "", block.reason));
  return box;
}

const BLOCKS = {
  insight: insightBlock,
  heading: (block) => el("h3", "block block-heading", block.text),
  text: paragraphBlock,
  highlight: paragraphBlock,
  stat: statBlock,
  quotes: quotesBlock,
  table: tableBlock,
  bar_chart: barChart,
  line_chart: lineChart,
  pie_chart: pieChart,
  flagged_block: flaggedBlock,
};

const drawBlock = (block) =>
  BLOCKS[block.type] ? BLOCKS[block.type](block) : el("p", "block block-flagged", "This part of the report can't be shown.");

// Fills a container, or says why it is empty.
function fill(target, nodes, emptyText) {
  const empty = () => el(target.tagName === "UL" ? "li" : "p", "nothing", emptyText);
  target.replaceChildren(...(nodes.length ? nodes : [empty()]));
}

// --- Issues and Strengths ------------------------------------------------------------------------

function themeCard(entry) {
  const card = el("article", "panel finding");
  const head = el("div", "finding-head");
  head.append(el("h2", "", entry.theme), el("span", `badge badge-${entry.kind}`, plural(entry.review_count, "review")));
  card.append(head);
  const impact = impactLine(entry);
  if (impact) card.append(impact);
  return openEvidenceOnClick(card, entry.theme, entry.review_ids, [entry.theme]);
}

// How much lower (or higher) the topic's reviews are rated than the others (stats.py, formatted by
// ledger.impact_label): "Impact on rating: −2.8★". No line at all when there is no clear impact.
function impactLine(entry) {
  return entry.impact ? el("p", "averages", `Impact on rating: ${entry.impact}`) : null;
}

function smallerTopic(entry) {
  const item = el("li");
  const text = el("span");
  text.append(el("strong", "", entry.theme));
  item.append(text, el("span", "", plural(entry.review_count, "review")));
  return openEvidenceOnClick(item, entry.theme, entry.review_ids, [entry.theme]);
}

// The backend's card limit (stats.MAIN_MAX_CARDS). If it changes there, change it here too.
const MAIN_CARD_LIMIT = 6;

// Whether the page may say its topics have too few reviews. "main" is false for such a topic, but also for one
// outside the card limit, so this is only claimed for 1 to 6 topics with none main.
const tooFewReviews = (topics) =>
  topics.length >= 1 && topics.length <= MAIN_CARD_LIMIT && !topics.some((topic) => topic.main);

function drawKindPage(page, kind, results) {
  const ranked = results.ranking[kind === "problem" ? "problems" : "strengths"];
  fill(
    byId(`${page}-cards`),
    ranked.filter((entry) => entry.main).map(themeCard),
    tooFewReviews(ranked) ? `No ${kind} is mentioned in enough reviews for the main list.` : "No topic made the main list.",
  );
  // The bubble matrix holds the top topics; a small button under it lists all the smaller ones.
  byId(`${page}-more`)?.remove();
  const rest = ranked.filter((entry) => !entry.main);
  if (rest.length) byId(`${page}-cards`).after(moreTopicsButton(rest, page));

  const smaller = byId(`${page}-smaller`);
  const count = results.totals[kind === "problem" ? "smaller_problems" : "smaller_strengths"];
  smaller.hidden = count === 0;
  smaller.querySelector(".smaller-title").textContent = `+ ${count} more ${count === 1 ? "topic" : "topics"}`;
  smaller.querySelector("ul").replaceChildren(...ranked.filter((entry) => !entry.main).map(smallerTopic));

  drawReport(page, results);
  // Items the tool was unsure about are not shown on the page (they stay in the page data, "flagged").
}

// Why a page's report area is empty.
function emptyReportReason(page, results) {
  const { problems, strengths } = results.ranking;
  const topics = { issues: problems, strengths, patterns: [...problems, ...strengths] }[page];
  return tooFewReviews(topics)
    ? "Not enough reviews mention these topics to draw a reliable chart or diagram."
    : "No chart, diagram or insight was produced for this page.";
}

// The blocks the agent put on a page, in order. Pattern blocks are drawn as cards instead.
function drawReport(page, results) {
  const blocks = results.report.filter((block) => block.page === page && block.type !== "pattern");
  const nodes = [];
  blocks.forEach((block) => {
    const node = drawBlock(block);
    const last = nodes[nodes.length - 1];
    if (block.type !== "pie_chart") {
      nodes.push(node);
    } else if (last?.classList.contains("pie-row")) {
      last.append(node); // pies that follow each other sit side by side (e.g. one per product)
    } else {
      const row = el("div", "block pie-row");
      row.append(node);
      nodes.push(row);
    }
  });
  const report = byId(`${page}-report`);
  // Correlations & trends also shows pattern cards under this box: with cards there, neither reason would be true.
  report.hidden = page === "patterns" && nodes.length === 0 && results.patterns.length > 0;
  fill(report, nodes, emptyReportReason(page, results));
}

// --- Correlations & trends -----------------------------------------------------------------------

// A pattern: the grade, then the agent's sentence as the main line, then one grey line with the comparison
// worked out by code and the number of reviews. The colour on the left says problem or strength.
function patternCard(block, kind) {
  const card = el("article", `panel finding pattern-card pattern-${kind}`);
  // Any pattern the backend does not grade "strong" is a weak link; "could be chance" only where the backend says so.
  const strong = block.grade === "strong";
  const couldBeChance = !strong && block.chance === "could be chance";
  const grade = strong ? "Strong evidence" : couldBeChance ? "Weak link, could be chance" : "Weak link";
  card.append(
    el("p", "pattern-grade", grade),
    el("p", "insight-line", reportText(block.text, block.numbers)),
    el("p", "pattern-sub", `${formatDates(block.comparison)} · ${plural(block.support, "review")}`),
  );
  return openEvidenceOnClick(card, block.theme, block.review_ids, [block.theme]);
}

function drawPatterns(results) {
  const kinds = new Map(
    [...results.ranking.problems, ...results.ranking.strengths].map((entry) => [entry.theme, entry.kind]),
  );
  // The backend lists patterns strongest first.
  const cards = results.patterns.map((p) => patternCard(results.report[p.block], kinds.get(p.theme) || "problem"));
  drawReport("patterns", results);
  fill(byId("pattern-cards"), cards, "No pattern was found.");
}

// --- Recommended actions ---------------------------------------------------------------------------

const addressLine = (a) => `${a.kind === "problem" ? "Aimed at" : "Builds on"}: ${a.theme}`;

// A theme a failed action names. "Addresses", not "Fixes": the action did not pass the checks.
const namedThemeLine = (a) =>
  a.rank ? `Addresses ${a.kind} ${a.rank} · ${a.theme}` : `Addresses ${a.kind} with no counted reviews · ${a.theme}`;

// An action that failed the checks: shown with what the backend could safely keep, never as a priority.
function failedActionCard(block) {
  const card = el("article", "panel action-card action-flagged");
  const reason = el("p");
  reason.append(el("strong", "", block.reason));
  card.append(el("p", "checking-label", "Needs checking"), el("h2", "", block.title || "Title not shown"), reason);
  if (block.text) card.append(el("p", "", reportText(block.text, block.numbers)));
  card.append(...block.addresses.map((a) => el("p", "link-note", namedThemeLine(a))));
  addNumbersNote(card, block.numbers);
  return openEvidenceOnClick(card, block.title || "This action", block.review_ids, block.addresses.map((a) => a.theme));
}

// What a clicked action shows: the detailed recommendation, its chart or stat if it has one, the topics it is
// aimed at (with their review counts and rating impact from the ranking), and a small link to the reviews.
function showActionDetail(block) {
  byId("evidence-popup-title").textContent = block.title;
  const lead = byId("evidence-popup-about");
  lead.textContent = reportText(block.text, block.numbers);
  lead.classList.add("action-lead");
  const parts = [];
  if (block.details) parts.push(el("p", "action-details", reportText(block.details, block.numbers)));
  if (block.visual) {
    const box = el("div", "action-visual");
    const visual = drawBlock(block.visual);
    visual.classList.remove("block");
    visual.querySelectorAll(".block-title, .covers, .table-scroll").forEach((node) => node.remove());
    box.append(visual);
    if (block.visual.cut) box.append(el("p", "chart-cut", block.visual.cut));
    parts.push(box);
  }
  const topics = el("ul", "action-topics");
  block.addresses.forEach((a) => {
    const entry = rankingByTheme[a.theme];
    const bits = [addressLine(a)];
    if (entry) bits.push(plural(entry.review_count, "review"));
    if (entry?.impact) bits.push(`Impact on rating: ${entry.impact}`);
    topics.append(el("li", "", bits.join(" · ")));
  });
  parts.push(topics);
  const known = block.review_ids.filter((id) => reviews[id]);
  if (known.length) {
    const link = el("button", "more-topics see-reviews", `See the ${plural(known.length, "review")} behind this`);
    link.type = "button";
    link.addEventListener("click", () => showEvidence(block.title, block.review_ids, block.addresses.map((a) => a.theme)));
    parts.push(link);
  }
  byId("evidence-popup-body").replaceChildren(...parts);
  byId("evidence-popup-list").replaceChildren();
  const popup = byId("evidence-popup");
  if (!popup.open) popup.showModal();
  popup.scrollTop = 0;
}

function actionCard(block) {
  if (block.type !== "action") return failedActionCard(block);
  const card = el("article", "panel action-card");
  const top = block.addresses[0]; // the highest-ranked theme the action addresses
  // The action's place in the list (ledger numbers them 1, 2, 3... in priority order); problems before strengths.
  card.append(el("span", `badge badge-${top.kind}`, `Priority ${block.priority}`));
  card.append(
    el("h2", "", block.title),
    el("p", "", reportText(block.text, block.numbers)),
    ...block.addresses.map((a) => el("p", "link-note", addressLine(a))),
  );
  addNumbersNote(card, block.numbers);
  return openOnClick(card, () => showActionDetail(block));
}

function drawActions(results) {
  // Already in priority order: the backend sorts them by code rank.
  const blocks = results.report.filter((block) => block.page === "actions");
  fill(byId("action-cards"), blocks.map(actionCard), "No action was suggested.");
  const failed = results.totals.failed_actions;
  const warning = byId("failed-actions");
  warning.hidden = failed === 0;
  warning.textContent =
    `${plural(failed, "action")} did not pass the checks. ` +
    `${failed === 1 ? "It stays" : "They stay"} on this page, marked "needs checking".`;
}

// --- Home ----------------------------------------------------------------------------------------

// Home is only the upload: it shows the counts and the skipped rows of the analysed file.
function drawHome(results, counts, skipped) {
  byId("file-counts").textContent =
    `${plural(counts.reviews_analysed, "review")} analysed · ${counts.reviews_skipped} skipped`;
  byId("why-skipped").hidden = skipped.length === 0;
  byId("skipped-list").replaceChildren(...skipped.map((row) => el("li", "", `Row ${row.row}: ${row.reason}`)));
  byId("file-result").hidden = false;
}

// --- Showing and clearing ------------------------------------------------------------------------

const showResultAreas = (shown) => {
  document.querySelectorAll("[data-results]").forEach((area) => (area.hidden = !shown));
  document.querySelectorAll("[data-empty]").forEach((note) => (note.hidden = shown));
};

// The counts and skipped rows under the upload box belong to the file that was analysed.
function hideUploadResult() {
  byId("file-result").hidden = true;
  byId("skipped-list").hidden = true; // the next list starts closed
  byId("why-skipped").setAttribute("aria-expanded", "false");
}

// "answer" is what POST /api/analyze returns: { page, counts, skipped }.
function renderResults(answer) {
  const results = answer.page;
  reviews = results.reviews;
  evidence = results.evidence || {};
  rankingByTheme = Object.fromEntries([...results.ranking.problems, ...results.ranking.strengths].map((e) => [e.theme, e]));
  drawKindPage("issues", "problem", results);
  drawKindPage("strengths", "strength", results);
  drawPatterns(results);
  drawActions(results);
  drawHome(results, answer.counts, answer.skipped);
  showResultAreas(true);
}

function clearResults() {
  reviews = {};
  evidence = {};
  rankingByTheme = {};
  showResultAreas(false);
  hideUploadResult();
  document
    .querySelectorAll("ul[data-results], [data-results] ul, [data-results] .report, [data-results] .cards")
    .forEach((box) => box.replaceChildren());
}
