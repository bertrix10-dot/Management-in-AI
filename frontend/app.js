// Page logic: sends reviews to the API and draws the ledger from its building blocks (text, quotes, charts,
// tables), with evidence links, "resolved by vote" marks and flagged findings.

// So far it only switches pages: clicking an element with data-go="name" shows the section with id="page-name".
document.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-go]");
  if (!trigger) return;
  document.querySelectorAll(".page").forEach((page) => {
    page.hidden = page.id !== `page-${trigger.dataset.go}`;
  });
  window.scrollTo(0, 0);
});
