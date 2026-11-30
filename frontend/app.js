// Page logic: switches pages, reads the chosen CSV file, sends it to the analysis (/api/analyze) and draws the
// answer into the pages: the ranking cards, the report agent's blocks (text, numbers, quotes, tables, charts,
// patterns, actions), "resolved by vote" marks and the items that need checking. Prints the report as a PDF.
// Every text from a review or from the analysis is inserted as plain text (textContent), never as HTML.

// Switching pages: clicking an element with data-go="name" shows the page section with id="name".
function showPage(name) {
  document.querySelectorAll(".page").forEach((page) => {
    page.hidden = page.id !== name;
  });
  window.scrollTo(0, 0);
}

document.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-go]");
  if (trigger) showPage(trigger.dataset.go);
});

// Report: the "Download PDF report" buttons open the browser's print window, which can save a PDF.
// What gets printed is set in style.css.
document.addEventListener("click", (event) => {
  if (event.target.closest("[data-print]")) window.print();
});

// Closed lists are opened while printing, so the report leaves nothing out, and closed again afterwards.
window.addEventListener("beforeprint", () => {
  document.querySelectorAll("details:not([open])").forEach((list) => {
    list.open = true;
    list.dataset.openedForPrint = "";
  });
});
window.addEventListener("afterprint", () => {
  document.querySelectorAll("details[data-opened-for-print]").forEach((list) => {
    list.open = false;
    delete list.dataset.openedForPrint;
  });
});

// Upload box: drop a file on it, or click it to browse. Only CSV files are accepted; any other file opens
// a pop-up.
const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("file-input");
const fileBox = document.getElementById("file-box");
const fileName = document.getElementById("file-name");
const fileStatus = document.getElementById("file-status");
const analyseButton = document.getElementById("analyse");
const filePopup = document.getElementById("file-popup");
const filePopupMessage = document.getElementById("file-popup-message");

// The chosen file, kept for the backend step: { file, text }. Null until a CSV file has been read.
// "file" is the untouched original; "text" is the file read as UTF-8.
let upload = null;
let latestChoice = 0;

function showFile(status, failed = false) {
  fileStatus.textContent = status;
  fileBox.classList.toggle("failed", failed);
  fileBox.hidden = false;
}

// Pop-up for a file that can't be read. "message" is its first line, so the backend's error message can be
// shown there later. The file is cleared as the pop-up opens, so closing it (OK or Esc) leaves nothing chosen.
function showFilePopup(message) {
  latestChoice++; // ignore an earlier file that is still being read
  upload = null;
  fileInput.value = "";
  fileBox.hidden = true;
  analyseButton.disabled = true;
  filePopupMessage.textContent = message;
  filePopup.showModal();
}

async function chooseFile(file) {
  if (!file.name.toLowerCase().endsWith(".csv")) {
    showFilePopup(`We can only read CSV files. "${file.name}" is a different type of file.`);
    return;
  }
  const choice = ++latestChoice;
  upload = null;
  analyseButton.disabled = true;
  fileName.textContent = file.name;
  fileCounts.textContent = "Click “Analyse reviews” to start.";
  showStatus("");
  skippedBox.hidden = true;
  showFile("Reading…");

  let text;
  try {
    text = await file.text();
  } catch {
    if (choice === latestChoice) showFile("Could not read", true);
    return;
  }
  if (choice !== latestChoice) return; // a newer file was chosen while this one was being read

  upload = { file, text };
  showFile("Ready");
  analyseButton.disabled = false;
}

fileInput.addEventListener("change", () => {
  if (fileInput.files.length) chooseFile(fileInput.files[0]);
  fileInput.value = ""; // so that choosing the same file again still counts as a change
});

dropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  dropzone.classList.add("dragging");
});
dropzone.addEventListener("dragleave", (event) => {
  if (!dropzone.contains(event.relatedTarget)) dropzone.classList.remove("dragging");
});
dropzone.addEventListener("drop", (event) => {
  event.preventDefault();
  dropzone.classList.remove("dragging");
  const file = event.dataTransfer.files[0];
  if (file) chooseFile(file);
});

// Without this, a file dropped just outside the box would open in the browser and replace the page.
["dragover", "drop"].forEach((type) => {
  window.addEventListener(type, (event) => event.preventDefault());
});

// --- Analysis: send the file, wait, draw the answer ----------------------------------------------------------

const analysisStatus = document.getElementById("analysis-status");
const fileCounts = document.getElementById("file-counts");
const skippedBox = document.getElementById("skipped");

function showStatus(message, failed = false) {
  analysisStatus.textContent = message;
  analysisStatus.classList.toggle("failed", failed);
  analysisStatus.hidden = !message;
}

analyseButton.addEventListener("click", async () => {
  if (!upload) return;
  const { file } = upload;
  analyseButton.disabled = true;
  showStatus("Analysing… this can take a few minutes. Keep this page open.");
  try {
    const response = await fetch(`/api/analyze?filename=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    let data = {};
    try {
      data = await response.json();
    } catch {
      // the answer was not JSON: the message below covers it
    }
    if (!response.ok) {
      showStatus(data.error || `The analysis did not finish (error ${response.status}). Please try again.`, true);
      return;
    }
    drawResults(data);
    showStatus("");
    showPage("issues");
  } catch {
    showStatus("The server could not be reached. Check that it is running, then try again.", true);
  } finally {
    analyseButton.disabled = !upload;
  }
});

// --- Small helpers ------------------------------------------------------------------------------------------

let reviews = {}; // review id -> { product, date, rating, comment } (never the buyer)
let themeKinds = {}; // theme name -> "problem" or "strength"

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

// Dates are kept as YYYY-MM-DD by the backend and shown day-month-year (EU users).
function euDate(iso) {
  const [year, month, day] = iso.split("-");
  return `${day}-${month}-${year}`;
}

function reviewRef(id) {
  const review = reviews[id];
  const parts = [`Review ${id}`];
  if (review) {
    parts.push(euDate(review.date), `${review.rating}★`);
    if (review.product) parts.push(review.product);
  }
  return el("span", "ref", parts.join(" · "));
}

function voteMark(resolved) {
  return resolved ? el("span", "vote-mark", "resolved by vote") : null;
}

// Where the quote is in the review text. Quotes are checked ignoring case, spacing and curly vs. straight
// quotes, so the search ignores them too.
function findQuote(text, quote) {
  if (!text || !quote) return null;
  const pattern = quote
    .trim()
    .split(/\s+/)
    .map((word) =>
      word
        .replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
        .replace(/['‘’‚‛]/g, "['‘’‚‛]")
        .replace(/["“”„‟]/g, '["“”„‟]')
    )
    .join("\\s+");
  const match = new RegExp(pattern, "i").exec(text);
  return match ? [match.index, match.index + match[0].length] : null;
}

// The whole review with the checked quote highlighted; the quote alone if the text is not available.
function reviewWithQuote(id, quote, kind, resolvedByVote) {
  const paragraph = el("p", "review-text");
  paragraph.append(reviewRef(id), " ");
  const comment = reviews[id] ? reviews[id].comment : "";
  const at = findQuote(comment, quote);
  const mark = el("mark", kind === "strength" ? "mark-strength" : "mark-problem", at ? comment.slice(at[0], at[1]) : quote);
  if (at) paragraph.append(comment.slice(0, at[0]), mark, comment.slice(at[1]));
  else paragraph.append(mark);
  const vote = voteMark(resolvedByVote);
  if (vote) paragraph.append(" ", vote);
  return paragraph;
}

// What each number in a sentence covers, worked out by code (e.g. "40% = theme = Price").
function numbersNote(numbers) {
  if (!numbers || !numbers.length) return null;
  return el("p", "numbers-note", "What the numbers cover: " + numbers.map((n) => `${n.value} = ${n.covers}`).join("; "));
}

function formatValue(value, unit) {
  if (unit === "percent") return `${Math.round(value * 100)}%`;
  if (unit === "points") return `${value >= 0 ? "+" : ""}${Math.round(value * 100)} points`;
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

// --- Drawing the answer -------------------------------------------------------------------------------------

function drawResults(data) {
  const page = data.page;
  reviews = page.reviews || {};
  themeKinds = {};
  page.ranking.problems.forEach((entry) => (themeKinds[entry.theme] = "problem"));
  page.ranking.strengths.forEach((entry) => (themeKinds[entry.theme] = "strength"));

  const counts = data.counts;
  fileCounts.textContent = `${plural(counts.reviews_analysed, "review")} analysed · ${counts.reviews_skipped} skipped (could not be read)`;
  drawSkipped(data.skipped || []);

  drawThemePage("issues", page.ranking.problems, "problem", page);
  drawThemePage("strengths", page.ranking.strengths, "strength", page);
  drawReport("patterns", page);
  document.querySelectorAll("#patterns .wrap-narrow > article.finding").forEach((node) => node.remove());
  drawActions(page);
}

function drawSkipped(skipped) {
  const list = skippedBox.querySelector("ul");
  list.replaceChildren(...skipped.map((row) => el("li", null, `Row ${row.row}: ${row.reason}`)));
  skippedBox.hidden = !skipped.length;
}

function themeCard(entry, rank) {
  const card = el("article", "panel finding");
  const head = el("div", "finding-head");
  const word = entry.kind === "problem" ? "Problem" : "Strength";
  head.append(el("h2", null, `${word} ${rank} · ${entry.theme}`), el("span", `badge badge-${entry.kind}`, plural(entry.review_count, "review")));
  card.append(head);
  const facts = [`${entry.share} of reviews`, `average rating ${entry.average_rating}★`];
  if (entry.resolved_by_vote) facts.push(`${entry.resolved_by_vote} resolved by vote`);
  card.append(el("p", "card-facts", facts.join(" · ")));
  const quote = entry.quotes && entry.quotes[0];
  if (quote) card.append(reviewWithQuote(quote.review_id, quote.quote, entry.kind, quote.resolved_by_vote));
  return card;
}

// Issues or Strengths: the ranked cards (main list), the smaller topics, the agent's blocks, items needing checking.
function drawThemePage(pageId, entries, kind, page) {
  const section = document.getElementById(pageId);
  section.querySelectorAll(".wrap-narrow > article.finding, .wrap-narrow > .empty-note").forEach((node) => node.remove());
  const smaller = section.querySelector(".smaller");
  const main = entries.filter((entry) => entry.main);
  const small = entries.filter((entry) => !entry.main);
  main.forEach((entry, index) => smaller.before(themeCard(entry, index + 1)));
  if (!main.length) {
    smaller.before(el("p", "empty-note", `No ${kind} came up in enough reviews for the main list.`));
  }

  smaller.querySelector("summary span").textContent = `+ ${plural(small.length, "more topic")}`;
  smaller.querySelector("ul").replaceChildren(
    ...small.map((entry) => {
      const item = el("li");
      const left = el("span");
      left.append(el("strong", null, entry.theme), " ");
      const quote = entry.quotes && entry.quotes[0];
      if (quote) left.append(el("span", "ref", `Review ${quote.review_id}`), ` “${quote.quote}”`);
      item.append(left, el("span", null, plural(entry.review_count, "review")));
      return item;
    })
  );
  smaller.hidden = !small.length;

  drawReport(pageId, page);

  const checking = section.querySelector(".checking");
  const flagged = page.flagged.filter((item) => item.page === pageId);
  checking.querySelector("ul").replaceChildren(
    ...flagged.map((item) => {
      const row = el("li");
      const span = el("span", null, `Review ${item.review_id} · ${item.topic}: “${item.quote}”`);
      span.append(el("br"), el("strong", null, item.reason));
      row.append(span);
      return row;
    })
  );
  checking.hidden = !flagged.length;
}

// The report agent's blocks for one page, in the agent's order. Actions are drawn on their own page.
function drawReport(pageId, page) {
  const area = document.querySelector(`#${pageId} .report`);
  area.className = "report report-filled";
  const blocks = page.report.filter((block) => block.page === pageId && block.type !== "action");
  area.replaceChildren();
  blocks.forEach((block) => {
    const node = drawBlock(block);
    if (!node) return;
    // Pie charts that follow each other sit side by side (e.g. one per product).
    if (block.type === "pie_chart") {
      const last = area.lastElementChild;
      if (last && last.classList.contains("pie-row")) last.append(node);
      else {
        const row = el("div", "pie-row");
        row.append(node);
        area.append(row);
      }
    } else {
      area.append(node);
    }
  });
  if (!blocks.length) area.append(el("p", "empty-note", "No further insights for this page."));
}

// A pie chart: slices and percentages come from the backend (top 4 + "Other"); this only draws them.
const PIE_COLOURS = ["#233a5e", "#2f7a6d", "#c0392b", "#b95c0a", "#9aa3b2"];

function drawPie(block) {
  const box = el("div", "panel pie-box");
  box.append(el("h4", null, block.title));
  const size = 160;
  const radius = 70;
  const centre = size / 2;
  const chart = svg("svg", { viewBox: `0 0 ${size} ${size}`, class: "pie-chart", role: "img", "aria-label": block.title });
  const legend = el("ul", "pie-legend");
  let angle = -Math.PI / 2;
  block.slices.forEach((slice, index) => {
    const colour = slice.label === "Other" ? PIE_COLOURS[PIE_COLOURS.length - 1] : PIE_COLOURS[index % (PIE_COLOURS.length - 1)];
    const part = slice.value / block.total;
    if (part >= 0.9999) {
      chart.append(svg("circle", { cx: centre, cy: centre, r: radius, fill: colour }));
    } else {
      const end = angle + part * 2 * Math.PI;
      const [x1, y1] = [centre + radius * Math.cos(angle), centre + radius * Math.sin(angle)];
      const [x2, y2] = [centre + radius * Math.cos(end), centre + radius * Math.sin(end)];
      const largeArc = part > 0.5 ? 1 : 0;
      chart.append(svg("path", { d: `M ${centre} ${centre} L ${x1} ${y1} A ${radius} ${radius} 0 ${largeArc} 1 ${x2} ${y2} Z`, fill: colour }));
      angle = end;
    }
    const item = el("li", "legend-key", `${slice.label}: ${slice.share}`);
    item.style.setProperty("--colour", colour);
    legend.append(item);
  });
  box.append(chart, legend, el("p", "numbers-note", block.caption));
  return box;
}

function drawBlock(block) {
  switch (block.type) {
    case "heading":
      return el("h3", "report-heading", block.text);
    case "text":
    case "highlight": {
      const box = el("div", block.type === "highlight" ? "highlight" : "report-text");
      box.append(el("p", null, block.text));
      const note = numbersNote(block.numbers);
      if (note) box.append(note);
      return box;
    }
    case "stat": {
      const box = el("div", "panel stat-block");
      box.append(el("strong", "stat-value", block.value), el("span", "stat-label", block.label), el("small", "numbers-note", block.covers));
      return box;
    }
    case "quotes": {
      const box = el("div", "report-quotes");
      block.quotes.forEach((q) => box.append(reviewWithQuote(q.review_id, q.quote, themeKinds[q.theme], q.resolved_by_vote)));
      return box;
    }
    case "table":
      return drawTable(block);
    case "bar_chart":
      return drawBarChart(block);
    case "line_chart":
      return drawLineChart(block);
    case "pie_chart":
      return drawPie(block);
    case "pattern":
      return drawPattern(block);
    case "flagged_block":
      return el("p", "notice", `⚠ ${block.reason}`);
    default:
      return null;
  }
}

function drawTable(block) {
  const box = el("div", "panel table-box");
  box.append(el("h4", null, block.title));
  const table = el("table");
  const head = el("tr");
  block.columns.forEach((column) => head.append(el("th", null, column.replaceAll("_", " "))));
  table.append(head);
  block.rows.forEach((row) => {
    const line = el("tr");
    row.forEach((cell) => line.append(el("td", null, cell)));
    table.append(line);
  });
  box.append(table);
  if (block.total_rows > block.rows.length) box.append(el("p", "numbers-note", `Showing the first ${block.rows.length} of ${block.total_rows} rows.`));
  return box;
}

function drawBarChart(block) {
  const box = el("div", "panel chart-box");
  box.append(el("h4", null, block.title));
  const all = block.series.flatMap((series) => series.points.map((point) => Math.abs(point[1])));
  const max = Math.max(...all, 0) || 1;
  block.series.forEach((series) => {
    if (block.series.length > 1) box.append(el("p", "series-name", series.name));
    const list = el("ul", "bars");
    series.points.forEach(([x, y]) => {
      const item = el("li");
      const track = el("span", "bar-track");
      const bar = el("span", "bar");
      bar.style.width = `${(Math.abs(y) / max) * 100}%`;
      track.append(bar);
      item.append(el("span", "bar-label", String(x)), track, el("strong", null, formatValue(y, block.y_unit)));
      list.append(item);
    });
    box.append(list);
  });
  return box;
}

const SVG = "http://www.w3.org/2000/svg";
const LINE_COLOURS = ["#2f7a6d", "#c0392b", "#233a5e", "#b95c0a", "#3f7d58", "#6b4fa0"];

function svg(tag, attributes) {
  const node = document.createElementNS(SVG, tag);
  Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, value));
  return node;
}

function drawLineChart(block) {
  const box = el("div", "panel chart-box");
  box.append(el("h4", null, block.title));
  const xs = [...new Set(block.series.flatMap((series) => series.points.map((point) => String(point[0]))))].sort();
  const max = Math.max(...block.series.flatMap((series) => series.points.map((point) => point[1])), 0) || 1;
  const width = 560;
  const height = 200;
  const left = 44;
  const right = 12;
  const top = 12;
  const bottom = 28;
  const xAt = (x) => left + (xs.length > 1 ? (xs.indexOf(String(x)) / (xs.length - 1)) * (width - left - right) : (width - left - right) / 2);
  const yAt = (y) => top + (1 - y / max) * (height - top - bottom);
  const chart = svg("svg", { viewBox: `0 0 ${width} ${height}`, class: "line-chart", role: "img", "aria-label": block.title });
  chart.append(svg("line", { x1: left, y1: yAt(0), x2: width - right, y2: yAt(0), class: "axis-line" }));
  [[max, top + 4], [0, yAt(0)]].forEach(([value, y]) => {
    const label = svg("text", { x: 0, y: y + 4, class: "axis-label" });
    label.textContent = formatValue(value, block.y_unit);
    chart.append(label);
  });
  [xs[0], xs[xs.length - 1]].forEach((x, index) => {
    const label = svg("text", { x: xAt(x), y: height - 8, class: "axis-label", "text-anchor": index ? "end" : "start" });
    label.textContent = x;
    chart.append(label);
  });
  const legend = el("p", "chart-legend");
  block.series.forEach((series, index) => {
    const colour = LINE_COLOURS[index % LINE_COLOURS.length];
    const points = [...series.points].sort((a, b) => String(a[0]).localeCompare(String(b[0])));
    chart.append(svg("polyline", { points: points.map(([x, y]) => `${xAt(x)},${yAt(y)}`).join(" "), stroke: colour, class: "series-line" }));
    const key = el("span", "legend-key", series.name);
    key.style.setProperty("--colour", colour);
    legend.append(key);
  });
  box.append(chart, legend);
  return box;
}

function drawPattern(block) {
  const card = el("article", "panel finding pattern");
  const head = el("div", "finding-head");
  head.append(
    el("h2", null, `${block.theme} · ${block.group}`),
    el("span", `badge grade-${block.grade}`, block.grade === "strong" ? "Strong pattern" : "Possible pattern")
  );
  card.append(head, el("p", "comparison", block.comparison));
  card.append(el("p", "card-facts", `${block.lift} · ${block.chance} · ${plural(block.support, "supporting review")}`));
  card.append(el("p", null, block.text));
  const note = numbersNote(block.numbers);
  if (note) card.append(note);
  block.quotes.forEach((q) => card.append(reviewWithQuote(q.review_id, q.quote, themeKinds[block.theme], q.resolved_by_vote)));
  return card;
}

// Strategic actions: in priority order (problems first, by the rank of the theme they fix), each with its checked
// quotes. Actions that could not be checked stay on the page, marked "needs checking".
function drawActions(page) {
  const section = document.getElementById("actions");
  section.querySelectorAll(".action-card, .wrap-narrow > .empty-note").forEach((node) => node.remove());
  const warning = section.querySelector(".actions-warning");
  const rankKey = (action) => {
    const best = action.addresses[0];
    return best ? [best.kind === "problem" ? 0 : 1, best.rank] : [2, 0];
  };
  const actions = page.report
    .filter((block) => block.type === "action")
    .sort((a, b) => rankKey(a)[0] - rankKey(b)[0] || rankKey(a)[1] - rankKey(b)[1]);
  let priority = 0;
  actions.forEach((action) => {
    const card = el("article", "panel action-card");
    const best = action.addresses[0];
    const fixesProblem = best && best.kind === "problem";
    card.append(el("span", `badge ${fixesProblem ? "badge-problem" : "badge-strength"}`, fixesProblem ? `Priority ${++priority}` : "Build on strength"));
    card.append(el("h2", null, action.title), el("p", null, action.text));
    const note = numbersNote(action.numbers);
    if (note) card.append(note);
    action.quotes.forEach((q) => {
      const quote = el("blockquote");
      quote.append(reviewRef(q.review_id), ` “${q.quote}”`);
      const vote = voteMark(q.resolved_by_vote);
      if (vote) quote.append(" ", vote);
      card.append(quote);
    });
    action.addresses.forEach((a) => {
      card.append(el("p", "link-note", a.kind === "problem" ? `Fixes problem ${a.rank} · ${a.theme}` : `Builds on strength ${a.rank} · ${a.theme}`));
    });
    warning.before(card);
  });
  const failed = page.report.filter((block) => block.type === "flagged_block" && block.page === "actions");
  failed.forEach((block) => {
    const card = el("article", "panel action-card needs-checking");
    card.append(el("span", "badge badge-check", "Needs checking"), el("h2", null, "An action that could not be checked"), el("p", null, block.reason));
    warning.before(card);
  });
  if (!actions.length && !failed.length) warning.before(el("p", "empty-note", "No actions were suggested."));
  warning.textContent = `⚠ ${plural(failed.length, "action")} could not be backed by checked quotes. They stay on this page, marked "needs checking".`;
  warning.hidden = !failed.length;
}
