// Guide (experiment): the loading-screen robot appears on Issues once results are shown, with a short tip.
// Self-contained: remove this file and its <script> line to take it out. It reuses the robot drawn on the loading
// screen. "Got it" hides it until the page is reloaded.
(() => {
  let dismissed = false; // "Got it" lasts until the page is reloaded

  const issues = document.getElementById("issues");
  const results = issues?.querySelector("[data-results]");
  const robot = document.querySelector("#loading .robot-bob");
  if (!issues || !results || !robot) return;

  const guide = document.createElement("aside");
  guide.className = "guide";
  guide.hidden = true;
  guide.setAttribute("aria-label", "Tip");

  const bubble = document.createElement("div");
  bubble.className = "guide-bubble";
  const tip = document.createElement("p");
  tip.append(Object.assign(document.createElement("strong"), { textContent: "Tip: " }), "click any topic to see the reviews behind it.");
  const scroll = document.createElement("p");
  scroll.textContent = "Scroll down for more insights.";
  const close = document.createElement("button");
  close.type = "button";
  close.className = "guide-close";
  close.textContent = "Got it";
  bubble.append(tip, scroll, close);

  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "30 14 160 136");
  svg.setAttribute("class", "guide-robot");
  svg.setAttribute("aria-hidden", "true");
  svg.append(robot.cloneNode(true));

  guide.append(bubble, svg);
  document.body.append(guide);

  const update = () => {
    guide.hidden = issues.hidden || results.hidden || dismissed;
  };
  close.addEventListener("click", () => {
    dismissed = true;
    update();
  });
  const watch = new MutationObserver(update);
  watch.observe(issues, { attributes: true, attributeFilter: ["hidden"] });
  watch.observe(results, { attributes: true, attributeFilter: ["hidden"] });
  update();
})();
