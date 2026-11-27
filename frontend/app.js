// Page logic: sends reviews to the API and draws the ledger from its building blocks (text, quotes, charts,
// tables), with evidence links, "resolved by vote" marks and flagged findings.
// So far it switches pages, reads a chosen reviews file in the browser and prints the report.
// Nothing is sent anywhere.

// Switching pages: clicking an element with data-go="name" shows the section with id="page-name".
document.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-go]");
  if (!trigger) return;
  document.querySelectorAll(".page").forEach((page) => {
    page.hidden = page.id !== `page-${trigger.dataset.go}`;
  });
  window.scrollTo(0, 0);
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

// Upload box: drop a file on it, or click it to browse. Any file type is accepted.
const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("file-input");
const fileBox = document.getElementById("file-box");
const fileName = document.getElementById("file-name");
const fileStatus = document.getElementById("file-status");
const analyseButton = document.getElementById("analyse");

// The chosen file, kept for the backend step: { file, text }. Null until a file has been read.
// "file" is the untouched original; "text" is not a faithful copy of non-text files such as .zip.
let upload = null;
let latestChoice = 0;

function showFile(status, failed = false) {
  fileStatus.textContent = status;
  fileBox.classList.toggle("failed", failed);
  fileBox.hidden = false;
}

async function chooseFile(file) {
  const choice = ++latestChoice;
  upload = null;
  analyseButton.disabled = true;
  fileName.textContent = file.name;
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
