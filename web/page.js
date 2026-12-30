// Puts the terminal in front of the list of files. The list is the page: it works without this script, and
// it stays when anything in here fails.
import { Ghostty, Terminal, FitAddon } from "../ghostty-web-0.4.0/ghostty-web.js";
import { Shell } from "./shell.js";
import { Line } from "./line.js";

const $ = (id) => document.getElementById(id);
const screen = $("screen"), toggle = $("toggle"), form = $("ask"), input = $("line");
const touch = matchMedia("(pointer: coarse)").matches;

const href = (path) => path.split("/").map(encodeURIComponent).join("/");
const folder = (path) => (path === "/" ? "/" : href(path) + "/");

async function get(url) {
  const r = await fetch(url, { cache: "no-cache" });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`the server says ${r.status}`);
  return r;
}

/** The server's own page of a folder, or null. */
async function page(path) {
  const r = await get(folder(path));
  const doc = r && new DOMParser().parseFromString(await r.text(), "text/html");
  return doc?.getElementById("files") ? doc : null;
}

async function text(path, max = 1_000_000) {
  const r = await get(href(path));
  if (!r) return null;
  const reader = r.body.getReader(), parts = [];
  let n = 0;
  while (n <= max) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    n += value.length;
  }
  if (n > max) reader.cancel();
  return { text: await new Blob(parts).text(), cut: n > max };
}

async function main() {
  const ghostty = await Ghostty.load(new URL("../ghostty-web-0.4.0/ghostty-vt.wasm", import.meta.url).href);
  document.body.classList.add("ready");
  const term = new Terminal({
    ghostty, convertEol: true, cursorBlink: false, scrollback: 2_000_000, fontSize: touch ? 13 : 15, disableStdin: touch,
    fontFamily: 'ui-monospace, "Cascadia Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace',
    theme: { background: "#01080e", foreground: "#d6dde3", cursor: touch ? "#01080e" : "#1489f2", cursorAccent: "#01080e",
             selectionBackground: "#0c4a80", selectionForeground: "#ffffff", red: "#ff8272", brightBlack: "#8796a3", brightBlue: "#5fb0f9" },
  });
  const wanted = () => { try { return localStorage.getItem("view"); } catch { return null; } };
  function view(name, keep) {
    document.body.classList.toggle("term", name === "term");
    toggle.textContent = name === "term" ? "Plain list" : "Terminal";
    for (const a of document.querySelectorAll("#files a")) a.tabIndex = name === "term" ? -1 : 0;
    if (keep) try { localStorage.setItem("view", name); } catch { /* private window */ }
  }
  document.body.classList.add("term");   // the terminal measures its box when it opens
  term.open(screen);
  screen.tabIndex = -1;                  // the library's own text field takes the keys
  term.textarea.setAttribute("aria-label", "Terminal. The same files are in the list after it. Press Escape to leave.");
  const fit = new FitAddon();
  term.loadAddon(fit);
  fit.fit();
  fit.observeResize();

  let doc = document;
  const sh = new Shell({
    async list(path) {
      const d = await page(path);
      if (d) doc = d;
      return d && [...d.querySelectorAll("#files a[data-name]")].map((a) =>
        ({ name: a.dataset.name.replace(/\/$/, ""), dir: a.dataset.dir === "true", size: Number(a.dataset.size) }));
    },
    text,
    print: (s) => term.write(s),
    roomy: touch,
    clear: () => term.write("\x1b[H\x1b[2J\x1b[3J"),
    copy: (s) => navigator.clipboard.writeText(s),
    download(path) {
      const a = document.createElement("a");
      a.href = href(path);
      a.download = "";
      document.body.append(a);
      a.click();
      a.remove();
    },
    moved(path) {   // the list and the address follow
      if (doc !== document) $("list").replaceWith(document.adoptNode(doc.getElementById("list")));
      doc = document;
      document.title = `${path} - Fusion kernels`;
      history.replaceState(null, "", folder(path));
      view(document.body.classList.contains("term") ? "term" : "list");
    },
  }, location.origin, decodeURIComponent(location.pathname).replace(/\/+$/, "") || "/");

  const line = new Line((s) => term.write(s), () => term.cols, () => {
    const plain = `${sh.cwd} $ `;
    return { plain, shown: `\x1b[94m${sh.cwd}\x1b[0m $ ` };
  });
  let jobs = Promise.resolve();
  /** One thing at a time; what is typed meanwhile waits. */
  const queue = (job) => (jobs = jobs.then(job).catch((e) => console.error(e)));
  const run = (text) => queue(async () => {
    line.set(text);
    line.finish();
    await sh.run(text);
    line.start();
  });

  async function key(k) {
    if (k === "\r") {
      const text = line.finish();
      await sh.run(text);
      return line.start();
    }
    if (k === "\x03") { line.finish("^C"); return line.start(); }
    if (k === "\x0c") { term.write("\x1b[H\x1b[2J"); return line.start(); }
    if (k !== "\t") return line.key(k);
    const got = await sh.complete(line.text.slice(0, line.at));
    if (got.choices) {
      const { text, at } = line;
      line.set(text);
      term.write("\r\n" + got.choices.join("  ") + "\r\n");
      line.row = 0;
      return line.set(text, at);
    }
    line.set(got.line + line.text.slice(line.at), got.line.length);
  }
  term.onData((data) => {
    // A paste can hold many lines; each key code comes alone.
    for (const k of data.startsWith("\x1b") ? [data] : data.replace(/\r?\n/g, "\r").split(/([\x00-\x1f\x7f])/)) if (k) queue(() => key(k));
  });
  term.attachCustomKeyEventHandler((e) => {
    if (e.key === "Escape") { toggle.focus(); return true; }
    if ((e.ctrlKey || e.metaKey) && e.code === "KeyC" && term.hasSelection()) {
      queue(() => navigator.clipboard.writeText(term.getSelection()));
      return true;
    }
    return false;
  });

  /** The underlined word at a point of the screen, also when it goes on in the next row. */
  function wordAt(x, y) {
    const box = screen.querySelector("canvas").getBoundingClientRect(), m = term.renderer.getMetrics();
    const col = Math.floor((x - box.left) / m.width), row = Math.floor((y - box.top) / m.height);
    if (col < 0 || row < 0 || col >= term.cols || row >= term.rows) return null;
    const buf = term.buffer.active, top = buf.length - term.rows - Math.floor(term.getViewportY());
    const cell = (i) => buf.getLine(Math.floor(i / term.cols))?.getCell(i % term.cols);
    const on = (i) => i >= 0 && cell(i)?.isUnderline();
    let a = (top + row) * term.cols + col, b = a, s = "";
    if (!on(a)) return null;
    while (on(a - 1)) a--;
    while (on(b + 1)) b++;
    for (let i = a; i <= b; i++) s += cell(i).getChars() || " ";
    return sh.taps.has(s) ? s : null;
  }
  function act(x, y, near = 0) {   // a finger may miss by `near` pixels
    const word = wordAt(x, y) ?? (near ? wordAt(x, y - near) ?? wordAt(x, y + near) : null);
    for (const l of (word && sh.tapped(word)) || []) run(l);
    return !!word;
  }
  screen.addEventListener("click", (e) => { if (!term.hasSelection()) act(e.clientX, e.clientY); });
  screen.addEventListener("mousemove", (e) => { screen.style.cursor = wordAt(e.clientX, e.clientY) ? "pointer" : "text"; });

  // The library does not scroll by finger, and it opens the keyboard at every touch.
  let finger = null;
  screen.addEventListener("touchstart", (e) => {
    const t = e.touches[0];
    finger = e.touches.length === 1 ? { x: t.clientX, y: t.clientY, last: t.clientY, moved: false } : null;
  }, { passive: true });
  screen.addEventListener("touchmove", (e) => {
    if (!finger) return;
    const y = e.touches[0].clientY, h = term.renderer.getMetrics().height, rows = Math.trunc((finger.last - y) / h);
    if (Math.abs(y - finger.y) > 8) finger.moved = true;
    if (rows) { term.scrollLines(rows); finger.last -= rows * h; }
    if (finger.moved && e.cancelable) e.preventDefault();
  }, { passive: false });
  screen.addEventListener("touchend", (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (finger && !finger.moved && !act(finger.x, finger.y, 10)) input.focus();
    finger = null;
  }, { capture: true });

  // Phones get a common text field: their keyboards do not reach the library's hidden one.
  form.hidden = !touch;
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (input.value.trim()) run(input.value);
    input.value = "";
  });

  toggle.addEventListener("click", () => {
    const list = document.body.classList.contains("term");
    view(list ? "list" : "term", true);
    if (!list) { fit.fit(); if (!touch) term.focus(); }
  });
  view(wanted() === "list" ? "list" : "term");
  toggle.hidden = false;
  if (touch || wanted() === "list") document.activeElement?.blur();

  queue(async () => {
    term.write("Fusion's Linux kernels, with their source.\r\nType " + sh.tap("help", "help") + ", or " +
      (touch ? "tap" : "click") + " an underlined name.\r\n\r\n");
    await sh.run("ls");
    line.start();
  });
}

main().catch((e) => {
  console.error(e);
  document.body.classList.remove("ready", "term");
});
