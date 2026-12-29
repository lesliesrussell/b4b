const files = [
  "README.md",
  "package.blood",
  "src/main.blood",
  "src/matcher.blood",
  "src/terminal.blood",
  "tests/smoke.py",
  "tests/terminal.py",
];

const query = document.querySelector("#query");
const results = document.querySelector("#results");
const count = document.querySelector("#match-count");
const picked = document.querySelector("#picked");
let matches = [];
let active = 0;

function matchPositions(file, term) {
  const positions = [];
  let cursor = 0;
  for (const letter of term) {
    const next = file.indexOf(letter, cursor);
    if (next === -1) return null;
    positions.push(next);
    cursor = next + 1;
  }
  return positions;
}

function highlight(button, file, positions) {
  const marks = new Set(positions);
  for (let index = 0; index < file.length; index += 1) {
    if (marks.has(index)) {
      const mark = document.createElement("mark");
      mark.textContent = file[index];
      button.append(mark);
    } else {
      button.append(file[index]);
    }
  }
}

function setActive(index) {
  active = index;
  for (const [row, button] of [...results.querySelectorAll("button")].entries()) {
    if (row === active) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
}

function select(index) {
  if (!matches[index]) return;
  setActive(index);
  picked.textContent = `Picked ${matches[index].file}`;
}

function render() {
  const term = query.value.trim().toLowerCase();
  matches = files.flatMap((file) => {
    const positions = matchPositions(file.toLowerCase(), term);
    return positions === null ? [] : [{ file, positions }];
  });
  active = 0;
  results.replaceChildren();
  count.textContent = `${matches.length} / ${files.length} files`;
  for (const [index, { file, positions }] of matches.entries()) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    highlight(button, file, positions);
    button.addEventListener("focus", () => setActive(index));
    button.addEventListener("click", () => select(index));
    li.append(button);
    results.append(li);
  }
  setActive(0);
}

query.addEventListener("input", () => {
  picked.textContent = "Choose a file to see the selection.";
  render();
});
query.addEventListener("keydown", (event) => {
  if (event.isComposing || matches.length === 0) return;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const step = event.key === "ArrowDown" ? 1 : -1;
    setActive((active + step + matches.length) % matches.length);
  } else if (event.key === "Enter") {
    event.preventDefault();
    select(active);
  }
});
render();

const copy = document.querySelector("#copy-command");
const copyStatus = document.querySelector("#copy-status");
copy.hidden = !navigator.clipboard;
copy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(document.querySelector("#build-command").textContent);
    copyStatus.textContent = "Commands copied.";
  } catch {
    copyStatus.textContent = "Select the commands to copy them.";
  }
});
