// Draws the backend's answer into the pages: ranking cards, the report agent's blocks, items needing checking,
// pattern and action cards, and the Home summaries.
// Every number, label and order comes from the backend. The only arithmetic here is geometry: bar lengths and
// line positions in the charts. All text is inserted as plain text, never as HTML.

let reviews = {}; // the cited reviews by id: { product, date, rating, comment }

// --- Small helpers -------------------------------------------------------------------------------

function el(tag, className = "", text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const byId = (id) => document.getElementById(id);
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const KIND_NAMES = { problem: "Problem", strength: "Strength" };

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

function reviewList(ids, label = "Reviews: ") {
  const line = el("p", "refs", label);
  ids.forEach((id) => line.append(reviewLink(id), " "));
  return line;
}

// Under quotes, only the cited reviews that are not already quoted above are listed.
function otherReviews(block) {
  const quoted = new Set(block.quotes.map((q) => q.review_id));
  const others = block.review_ids.filter((id) => !quoted.has(id));
  return others.length ? [reviewList(others, block.quotes.length ? "More reviews: " : "Reviews: ")] : [];
}

function quoteLine(q) {
  const block = el("blockquote", "quote");
  block.append(reviewLink(q.review_id, [q.quote]), ` “${q.quote}”`);
  if (q.theme) block.append(el("span", "quote-theme", q.theme));
  return block;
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
    const colour = slice.label === "Other" ? "series-5" : seriesClass(i);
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
  box.append(el("p", "", reportText(block.text, block.numbers)), reviewList(block.review_ids));
  addNumbersNote(box, block.numbers);
  return box;
}

// The number once, in one sentence written by the backend from the calculation.
function statBlock(block) {
  const box = el("div", "block block-stat");
  box.append(el("p", "stat-line", formatDates(block.sentence)));
  return box;
}

function quotesBlock(block) {
  const box = el("div", "block");
  box.append(...block.quotes.map(quoteLine));
  return box;
}

function flaggedBlock(block) {
  const box = el("div", "block block-flagged");
  box.append(el("strong", "", "Needs checking"), el("p", "", block.reason));
  return box;
}

const BLOCKS = {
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

function themeName(entry) {
  return `${KIND_NAMES[entry.kind]} ${entry.rank} · ${entry.theme}`;
}

function themeCard(entry) {
  const card = el("article", "panel finding");
  const head = el("div", "finding-head");
  head.append(el("h2", "", themeName(entry)), el("span", `badge badge-${entry.kind}`, plural(entry.review_count, "review")));
  card.append(head);
  if (entry.others_average) card.append(averagesLine(entry));
  [...new Set(entry.quotes.map((q) => q.review_id))].forEach((id) => {
    const own = entry.quotes.filter((q) => q.review_id === id);
    const line = el("p", "review-line");
    line.append(reviewLink(id, own.map((q) => q.quote)), " ");
    const text = reviews[id]?.comment || "";
    const missing = addMarkedText(line, text, own.map((q) => q.quote), `mark-${entry.kind}`);
    missing.forEach((quote) => line.append(" ", el("mark", `mark-${entry.kind}`, `“${quote}”`)));
    card.append(line);
  });
  return card;
}

// How the topic's reviews are rated compared with the other reviews (both computed in stats.py).
function averagesLine(entry) {
  return el("p", "averages", `Average ${entry.average_rating}★ vs ${entry.others_average}★ for the other reviews`);
}

function smallerTopic(entry) {
  const item = el("li");
  const text = el("span");
  text.append(el("strong", "", themeName(entry)), " ");
  entry.quotes.slice(0, 1).forEach((q) => text.append(reviewLink(q.review_id, [q.quote]), ` “${q.quote}”`));
  item.append(text, el("span", "", plural(entry.review_count, "review")));
  return item;
}

function flaggedItem(item) {
  const row = el("li");
  const text = el("span");
  const label = item.reason === "quote not found in the review" ? "Not found in the review: " : "";
  text.append(
    reviewLink(item.review_id, [item.quote]),
    ` · ${item.topic}`,
    el("br"),
    `${label}“${item.quote}”`,
    el("br"),
    el("strong", "", item.reason),
  );
  row.append(text);
  return row;
}

// The backend's card limit (stats.MAIN_MAX_CARDS). If it changes there, change it here too.
const MAIN_CARD_LIMIT = 5;

// Whether the page may say its topics have too few reviews. "main" is false for such a topic, but also for one
// outside the card limit, so this is only claimed for 1 to 5 topics with none main.
const tooFewReviews = (topics) =>
  topics.length >= 1 && topics.length <= MAIN_CARD_LIMIT && !topics.some((topic) => topic.main);

function drawKindPage(page, kind, results) {
  const ranked = results.ranking[kind === "problem" ? "problems" : "strengths"];
  fill(
    byId(`${page}-cards`),
    ranked.filter((entry) => entry.main).map(themeCard),
    tooFewReviews(ranked) ? `No ${kind} is mentioned in enough reviews for the main list.` : "No topic made the main list.",
  );

  const smaller = byId(`${page}-smaller`);
  const count = results.totals[kind === "problem" ? "smaller_problems" : "smaller_strengths"];
  smaller.hidden = count === 0;
  smaller.querySelector(".smaller-title").textContent = `+ ${count} more ${count === 1 ? "topic" : "topics"}`;
  smaller.querySelector("ul").replaceChildren(...ranked.filter((entry) => !entry.main).map(smallerTopic));

  drawReport(page, results);

  const flagged = results.flagged.filter((item) => item.page === page);
  const checking = byId(`${page}-checking`);
  checking.hidden = flagged.length === 0;
  checking.querySelector("ul").replaceChildren(...flagged.map(flaggedItem));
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

function patternCard(block, kind) {
  const card = el("article", "panel finding");
  const head = el("div", "finding-head");
  head.append(el("h2", "", block.theme), el("span", `badge badge-${kind}`, plural(block.support, "review")));
  // Any pattern the backend does not grade "strong" is a weak link; "could be chance" only where the backend says so.
  const strong = block.grade === "strong";
  const couldBeChance = !strong && block.chance === "could be chance";
  const grade = strong ? "Strong evidence" : couldBeChance ? "Weak link, could be chance" : "Weak link";
  const group = el("p", "pattern-group");
  group.append(el("span", "grade", grade), ` ${formatDates(block.group)}`);
  // The figures behind the sentence, for checking; "could be chance" is not said a second time.
  const figures = formatDates(block.detail) + (couldBeChance ? "" : ` · ${block.chance}`);
  card.append(
    head,
    group,
    el("p", "", reportText(block.text, block.numbers)),
    el("p", "comparison", formatDates(block.comparison)),
    el("p", "evidence", figures),
    ...block.quotes.map(quoteLine),
    ...otherReviews(block),
  );
  addNumbersNote(card, block.numbers);
  return card;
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

// --- Strategic actions ---------------------------------------------------------------------------

const addressLine = (a) => `${a.kind === "problem" ? "Fixes" : "Builds on"}: ${a.theme}`;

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
  if (block.review_ids.length) card.append(reviewList(block.review_ids));
  addNumbersNote(card, block.numbers);
  return card;
}

function actionCard(block) {
  if (block.type !== "action") return failedActionCard(block);
  const card = el("article", "panel action-card");
  const top = block.addresses[0]; // the highest-ranked theme the action addresses
  if (top.kind === "problem") card.append(el("span", "badge badge-problem", `Priority ${top.rank}`));
  card.append(
    el("h2", "", block.title),
    el("p", "", reportText(block.text, block.numbers)),
    ...block.quotes.map(quoteLine),
    ...block.addresses.map((a) => el("p", "link-note", addressLine(a))),
    ...otherReviews(block),
  );
  addNumbersNote(card, block.numbers);
  return card;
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

function drawHome(results, counts, skipped) {
  const top = [...results.ranking.problems.slice(0, 2), ...results.ranking.strengths.slice(0, 1)];
  fill(
    byId("home-findings"),
    top.map((entry) => {
      const item = el("li");
      item.append(el("span", "", themeName(entry)), el("span", `badge badge-${entry.kind}`, entry.review_count));
      return item;
    }),
    "No problem or strength was found.",
  );
  const checking = byId("home-checking");
  const toCheck = results.totals.needs_checking;
  checking.hidden = toCheck === 0;
  checking.textContent = `${plural(toCheck, "item")} ${toCheck === 1 ? "needs" : "need"} checking`;

  const actions = results.report.filter((block) => block.type === "action").slice(0, 3);
  fill(
    byId("home-actions"),
    actions.map((block) => {
      const first = block.addresses[0];
      const item = el("li");
      const line = el("p");
      line.append(
        el("strong", first.kind === "problem" ? "priority" : "strength", first.kind === "problem" ? `Priority ${first.rank}` : "Strength"),
        ` · ${block.title}`,
      );
      item.append(line, ...block.addresses.map((a) => el("small", "", addressLine(a))));
      return item;
    }),
    results.totals.failed_actions > 0 ? "No action passed the checks. See Strategic actions." : "No action was suggested.",
  );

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
  drawKindPage("issues", "problem", results);
  drawKindPage("strengths", "strength", results);
  drawPatterns(results);
  drawActions(results);
  drawHome(results, answer.counts, answer.skipped);
  showResultAreas(true);
}

function clearResults() {
  reviews = {};
  showResultAreas(false);
  hideUploadResult();
  byId("home-checking").hidden = true;
  document
    .querySelectorAll("ul[data-results], [data-results] ul, [data-results] .report, [data-results] .cards")
    .forEach((box) => box.replaceChildren());
}
