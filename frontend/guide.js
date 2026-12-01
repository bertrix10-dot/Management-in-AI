// Guide (experiment): the loading-screen robot gives a short tip in the top-right corner of a page.
// Self-contained: remove this file and its <script> line to take it out. It reuses the robot drawn on the loading
// screen. "Got it" hides a tip until the page is reloaded.
(() => {
  const robot = document.querySelector("#loading .robot-bob");
  if (!robot) return;

  // One tip: shown while `visible()` is true and it has not been dismissed. With `inside`, it sits in the page
  // flow (after that element) instead of floating in the top-right corner.
  function addGuide(lead, lines, watched, visible, inside = null) {
    let dismissed = false;
    const guide = document.createElement("aside");
    guide.className = "guide";
    guide.hidden = true;
    guide.setAttribute("aria-label", "Tip");

    const bubble = document.createElement("div");
    bubble.className = "guide-bubble";
    lines.forEach((line, i) => {
      const p = document.createElement("p");
      if (i === 0) p.append(Object.assign(document.createElement("strong"), { textContent: `${lead} ` }));
      p.append(line);
      bubble.append(p);
    });
    const close = document.createElement("button");
    close.type = "button";
    close.className = "guide-close";
    close.textContent = "Got it";
    bubble.append(close);

    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "30 14 160 136");
    svg.setAttribute("class", "guide-robot");
    svg.setAttribute("aria-hidden", "true");
    svg.append(robot.cloneNode(true));

    guide.append(bubble, svg);
    if (inside) {
      guide.classList.add("guide-inline");
      inside.after(guide);
    } else {
      document.body.append(guide);
    }

    const update = () => {
      guide.hidden = dismissed || !visible();
    };
    close.addEventListener("click", () => {
      dismissed = true;
      update();
    });
    const watch = new MutationObserver(update);
    watched.forEach((node) => watch.observe(node, { attributes: true, attributeFilter: ["hidden"] }));
    update();
  }

  // Home: how to start, just below the upload card so it never covers the headline or the card.
  const home = document.getElementById("home");
  const steps = home?.querySelector(".steps");
  if (home && steps) {
    addGuide("Hi!", ["Upload your reviews as a CSV file to get started."], [home], () => !home.hidden, steps);
  }

  // Issues, once results are shown: how to read them.
  const issues = document.getElementById("issues");
  const results = issues?.querySelector("[data-results]");
  if (issues && results) {
    addGuide(
      "Tip:",
      ["click any topic to see the reviews behind it.", "Scroll down for more insights."],
      [issues, results],
      () => !issues.hidden && !results.hidden,
    );
  }
})();
