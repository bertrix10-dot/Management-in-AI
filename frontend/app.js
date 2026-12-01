// Page logic: switches pages, takes the review file, sends it to the backend (POST /api/analyze) and prints
// the report. render.js draws the answer. The page must be opened through the server, not as a file.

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

// Report: "Download PDF report" (at the bottom of each results page) opens the browser's print window, which can save a PDF.
// What gets printed is set in style.css.
document.addEventListener("click", (event) => {
  if (event.target.closest("[data-print]")) window.print();
});

// "Why?" after the review counts shows or hides the rows that were skipped.
const whyButton = document.getElementById("why-skipped");
whyButton.addEventListener("click", () => {
  const list = document.getElementById("skipped-list");
  list.hidden = !list.hidden;
  whyButton.setAttribute("aria-expanded", String(!list.hidden));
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

// PDF report: one A4 sheet per results page. Just before printing, each page is measured at the sheet's width and
// scaled down (zoom) only as much as it needs to fit one sheet; after printing it goes back to normal.
const PRINT_PAGES = ["issues", "strengths", "patterns", "actions"];
const SHEET = { width: 718, height: 1047 }; // A4 at 96 px per inch, minus the 10 mm margins of @page (style.css)
const SHEET_SAFETY = 0.95; // screen and print layouts differ slightly (paper can be a bit taller): keep 5% room
const LOGO_ROOM = 80; // the report's logo sits above the first page

// A scaled-down page has more room per line, so its content re-flows and gets shorter: the largest scale that
// fits is found by trying (a binary search), not by one division.
function fitOnePage(page, room) {
  page.style.zoom = "1";
  if (page.getBoundingClientRect().height <= room) return;
  let fits = 0.3;
  let tooBig = 1;
  for (let step = 0; step < 9; step += 1) {
    const zoom = (fits + tooBig) / 2;
    page.style.zoom = String(zoom);
    if (page.getBoundingClientRect().height <= room) fits = zoom;
    else tooBig = zoom;
  }
  page.style.zoom = String(fits);
}

function fitPagesForPrint() {
  document.body.classList.add("measure-print"); // style.css: the print layout, applied on screen to measure it
  const pages = PRINT_PAGES.map((id) => document.getElementById(id)).filter(Boolean);
  const wasHidden = pages.map((page) => page.hidden);
  pages.forEach((page) => {
    page.hidden = false;
    page.style.zoom = "";
    page.style.width = `${SHEET.width}px`;
  });
  pages.forEach((page, i) => fitOnePage(page, (SHEET.height - (i === 0 ? LOGO_ROOM : 0)) * SHEET_SAFETY));
  pages.forEach((page, i) => {
    page.style.width = "";
    page.hidden = wasHidden[i];
  });
  document.body.classList.remove("measure-print");
}
window.addEventListener("beforeprint", fitPagesForPrint);
window.addEventListener("afterprint", () => {
  PRINT_PAGES.forEach((id) => document.getElementById(id)?.style.removeProperty("zoom"));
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
const filePopupTitle = document.getElementById("file-popup-title");
const filePopupHelp = document.getElementById("file-popup-help");

// The chosen file, ready to send: { file }. Null until a CSV file has been read.
let upload = null;
let latestChoice = 0;
let busy = false; // true while an analysis is running: no second request and no new file

function showFile(status, failed = false) {
  fileStatus.textContent = status;
  fileBox.classList.toggle("failed", failed);
  fileBox.hidden = false;
}

// Pop-up for a file that can't be read. "message" is its first line: ours, or the backend's error message.
// The file is cleared as the pop-up opens, so closing it (OK or Esc) leaves nothing chosen.
function showFilePopup(message) {
  latestChoice++; // ignore an earlier file that is still being read
  upload = null;
  fileInput.value = "";
  fileBox.hidden = true;
  analyseButton.disabled = true;
  hideUploadResult();
  filePopupTitle.textContent = "This File Can't Be Read";
  filePopupMessage.textContent = message;
  filePopupHelp.hidden = false;
  filePopup.showModal();
}

// The same pop-up for a problem that is not the file's: its own title, no CSV steps, and the file stays chosen
// so the manager can try again.
function showRunError(message) {
  filePopupTitle.textContent = "The analysis couldn't run";
  filePopupMessage.textContent = message;
  filePopupHelp.hidden = true;
  filePopup.showModal();
}

async function chooseFile(file) {
  if (busy) return;
  if (!file.name.toLowerCase().endsWith(".csv")) {
    showFilePopup(`We can only read CSV files. "${file.name}" is a different type of file.`);
    return;
  }
  const choice = ++latestChoice;
  upload = null;
  analyseButton.disabled = true;
  hideUploadResult();
  fileName.textContent = file.name;
  showFile("Reading…");

  try {
    await file.text(); // checks that the browser can read it
  } catch {
    if (choice === latestChoice) showFile("Could not read", true);
    return;
  }
  if (choice !== latestChoice) return; // a newer file was chosen while this one was being read

  upload = { file };
  showFile("Ready");
  analyseButton.disabled = false;
}

// Analysis: sends the chosen file to the backend and hands the answer to render.js.
const RUN_ERRORS = {
  unreachable:
    "The page could not reach the server. Check that it is running, open the page at http://127.0.0.1:8000 and try again. Your file is still selected.",
  unavailable: "The analysis service is not available right now. Your file is still selected, so you can try again.",
  unknown: "Something went wrong during the analysis. Your file is still selected, so you can try again.",
  display: "The results could not be shown. Your file is still selected, so you can try again.",
};

function setBusy(on) {
  busy = on;
  fileInput.disabled = on;
  dropzone.classList.toggle("busy", on);
  analyseButton.disabled = on || !upload;
  analyseButton.textContent = on ? "Analysing…" : "Analyse reviews";
  if (on) {
    showPage("loading"); // the loading screen replaces Home while the analysis runs
  } else {
    showPage("home"); // a finished analysis then opens Issues; a failed one stays here with its message
  }
}

async function analyse() {
  if (busy || !upload) return;
  const { file } = upload;
  setBusy(true);
  clearResults();
  showFile("Analysing…");

  let response = null;
  let answer = null;
  try {
    response = await fetch(`/api/analyze?filename=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    answer = await response.json().catch(() => null);
  } catch {
    // no reply at all: "response" stays null
  }
  setBusy(false);
  showFile("Ready");

  if (response?.ok && answer?.page) {
    try {
      renderResults(answer);
      showFile("Done");
      showPage("issues"); // Home is only the upload: the results open on Issues
    } catch (error) {
      console.error(error);
      clearResults();
      showRunError(RUN_ERRORS.display);
    }
  } else if (!response) {
    showRunError(RUN_ERRORS.unreachable);
  } else if ((response.status === 400 || response.status === 413) && typeof answer?.error === "string") {
    showFilePopup(answer.error); // the file's fault: the backend says what is wrong with it
  } else {
    // Not the file's fault. The backend's wording is technical, so it is not shown.
    showRunError(response.status === 503 ? RUN_ERRORS.unavailable : RUN_ERRORS.unknown);
  }
}

analyseButton.addEventListener("click", analyse);

fileInput.addEventListener("change", () => {
  if (fileInput.files.length) chooseFile(fileInput.files[0]);
  fileInput.value = ""; // so that choosing the same file again still counts as a change
});

dropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  if (busy) return;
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

// DEMO: http://127.0.0.1:8000/?demo draws made-up results (frontend/demo/results.json, real JACKETOWN reviews with
// hand-made themes and report) with no upload and no model calls. ?demo&loading previews the loading screen.
if (new URLSearchParams(location.search).has("demo")) {
  fetch("demo/results.json")
    .then((response) => response.json())
    .then((answer) => {
      renderResults(answer); // stays on Home, like a fresh visit
      // Home has no links to the results (a real upload opens Issues), so the demo adds one.
      const go = document.createElement("button");
      go.type = "button";
      go.className = "button button-navy";
      go.dataset.go = "issues";
      go.textContent = "View demo results";
      go.style.cssText = "display: block; width: auto; margin: 24px auto 0; padding: 0 18px;";
      document.querySelector("#home .steps").after(go);
    })
    .catch((error) => console.error("demo results could not be loaded", error));
  // ?demo&loading: preview the loading screen, as if an analysis were running (it never finishes).
  if (new URLSearchParams(location.search).has("loading")) setBusy(true);
}
