// The commands of the terminal on the mirror's page. A make-believe shell: it runs in the browser, reads
// the lists of files the web server shows to everybody, and sends nothing that is typed.
// No DOM in here, so tests/web-test.mjs runs it in Node.

export const REPO = "tryfusion-co/fusion-kernel";
const ISSUER = "https://token.actions.githubusercontent.com";
const ARCHES = ["amd64", "arm64"];
const KIT = /^\/(\d+\.\d+(?:\.\d+)?-fusion[1-9]\d*)\/(amd64|arm64)$/;
const BINARY = /\.(deb|xz|sign|tar|gz|zst|zip)$/;
const MAX_LINES = 400;          // of one file on the screen
const MAX_BYTES = 2_000_000;

const sgr = (n) => (s) => `\x1b[${n}m${s}\x1b[0m`;
const bold = sgr(1), dim = sgr(90), red = sgr(31);

export const isText = (name) => !BINARY.test(name);
export const parent = (path) => path.slice(0, path.lastIndexOf("/")) || "/";
export const base = (path) => path.slice(path.lastIndexOf("/") + 1);
export const join = (dir, name) => (dir === "/" ? "/" : dir + "/") + name;

/** An absolute path without "." , ".." or a slash at the end. */
export function resolve(cwd, arg = ".") {
  const from = arg.startsWith("/") || arg === "~" || arg.startsWith("~/") ? [] : cwd.split("/");
  const out = [];
  for (const p of [...from, ...arg.replace(/^~/, "").split("/")]) {
    if (p === "..") out.pop();
    else if (p && p !== ".") out.push(p);
  }
  return "/" + out.join("/");
}

/** What came from a file must not steer the terminal. */
export const clean = (s) => s.replace(/\r\n?/g, "\n").replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, "\ufffd");

export function human(n) {
  if (n < 1024) return n + " B";   // the units of the plain list
  for (const u of ["KiB", "MiB"]) if ((n /= 1024) < 1023.5) return (n < 9.95 ? n.toFixed(1) : Math.round(n)) + " " + u;
  return (n / 1024).toFixed(1) + " GiB";
}

function distance(a, b) {
  let row = [...Array(b.length + 1).keys()];
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++)
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] !== b[j - 1]));
    row = next;
  }
  return row[b.length];
}

export function nearest(word, words) {
  const [best, d] = words.map((w) => [w, distance(word.toLowerCase(), w.toLowerCase())])
    .sort((x, y) => x[1] - y[1])[0] ?? [];
  return best && d <= Math.max(1, Math.floor(word.length / 3)) ? best : null;
}

class Oops extends Error {}   // shown to the visitor as it is

/**
 * io.list(path)      [{name, dir, size}], or null when there is no such folder
 * io.text(path)      {text, cut}, or null when there is no such file
 * io.print(text)     to the screen; "\n" ends a line
 * io.roomy           true puts an empty row between names, for fingers
 * io.download(path), io.copy(text), io.clear(), io.moved(path)
 */
export class Shell {
  constructor(io, origin, cwd = "/") {
    Object.assign(this, { io, origin, cwd, taps: new Map(), folders: new Map(), copied: null });
  }

  /** Text that does something when it is clicked or tapped: `lines` are run as if typed. */
  tap(label, ...lines) {
    this.taps.set(label, lines);
    return `\x1b[4;94m${label}\x1b[0m`;
  }

  /** The shortest way to name `path` from here. */
  short(path) {
    if (path === this.cwd) return ".";
    const inside = this.cwd === "/" ? "/" : this.cwd + "/";
    return path.startsWith(inside) ? path.slice(inside.length) : path;
  }

  tapped(label) {
    const lines = this.taps.get(label);
    return lines?.map((l) => (typeof l === "string" ? l : `${l.verb} ${this.short(l.path)}`));
  }

  async list(path, fresh = true) {
    if (fresh || !this.folders.has(path)) this.folders.set(path, await this.io.list(path));
    return this.folders.get(path);
  }

  async find(path) {
    if (path === "/") return { name: "/", dir: true };
    return (await this.list(parent(path)))?.find((e) => e.name === base(path));
  }

  async file(verb, arg) {
    if (!arg) throw new Oops(`Which file? For example: ${verb} README.txt`);
    const path = resolve(this.cwd, arg), e = await this.find(path);
    if (!e) throw new Oops(await this.missing(arg, path));
    if (e.dir) throw new Oops(`${arg} is a folder. Look inside with: cd ${arg}`);
    return { path, e };
  }

  async missing(arg, path) {
    const near = nearest(base(path), ((await this.list(parent(path), false)) ?? []).map((e) => e.name));
    return `There is no ${arg} here.` + (near ? ` Did you mean ${near}?` : " Type ls to see what there is.");
  }

  show(dir, e) {
    const path = join(dir, e.name), label = e.name + (e.dir ? "/" : "");
    const does = e.dir ? [{ verb: "cd", path }, "ls"] : [{ verb: isText(e.name) ? "cat" : "download", path }];
    this.io.print(`${(e.dir ? "" : human(e.size)).padStart(8)}  ${this.tap(label, ...does)}\n${this.io.roomy ? "\n" : ""}`);
  }

  async run(line) {
    const [word, ...args] = line.trim().split(/\s+/);
    if (!word) return;
    const name = Object.hasOwn(ALIAS, word) ? ALIAS[word] : word;
    try {
      if (!Object.hasOwn(COMMANDS, name)) {
        const near = nearest(word, Object.keys(COMMANDS));
        throw new Oops(Object.hasOwn(KIND, word) ? KIND[word]
          : `I do not know "${word}".` + (near ? ` Did you mean ${near}?` : " Type help to see what I can do."));
      }
      const flags = args.filter((a) => /^-./.test(a)), rest = args.filter((a) => !/^-./.test(a));
      if (flags.length && name !== "ls") throw new Oops(`${name} takes no options here.`);
      if (rest.length > 1) throw new Oops(`${name} takes one name at a time.`);
      await COMMANDS[name].run(this, rest[0]);
    } catch (e) {
      this.io.print((e instanceof Oops ? e.message : red("That did not work: ") + clean(String(e.message))) + "\n");
    }
  }

  /** What Tab does: {line} with more text, or {choices}. */
  async complete(line) {
    const m = /^(\s*)(\S*)$/.exec(line);
    if (m) return this.pick(line, m[2], Object.keys(COMMANDS).map((c) => ({ text: c, end: " " })));
    const [, verb, word] = /^\s*(\S+)\s+(?:.*\s)?(\S*)$/.exec(line);
    const cmd = COMMANDS[Object.hasOwn(ALIAS, verb) ? ALIAS[verb] : verb];
    if (!cmd?.arg) return { line };
    const slash = word.lastIndexOf("/") + 1;
    const files = (await this.list(resolve(this.cwd, word.slice(0, slash) || "."), false)) ?? [];
    return this.pick(line, word.slice(slash), files.filter((e) => e.dir || cmd.arg !== "dir")
      .map((e) => ({ text: e.name, end: e.dir ? "/" : " " })));
  }

  pick(line, word, all) {
    const hits = all.filter((c) => c.text.startsWith(word));
    if (!hits.length) return { line };
    if (hits.length === 1) return { line: line + hits[0].text.slice(word.length) + hits[0].end };
    let common = hits[0].text;
    for (const { text } of hits) while (!text.startsWith(common)) common = common.slice(0, -1);
    return common.length > word.length ? { line: line + common.slice(word.length) } : { line, choices: hits.map((c) => c.text) };
  }
}

const ALIAS = { "?": "help", dir: "ls", ll: "ls", less: "cat", more: "cat", get: "download", wget: "download", cls: "clear" };
const KIND = {
  sudo: "No need: everything here is open to everybody.",
  rm: "Nothing can be removed here, not even by us.",
  exit: "You can just close the page. The files stay where they are.",
  curl: "This terminal has no network. In your own, curl works with every address of this site.",
};

const COMMANDS = {
  help: {
    text: "this list",
    async run(sh) {
      for (const [name, c] of Object.entries(COMMANDS)) {
        const usage = name + (c.use ? " " + c.use : "");
        sh.io.print((c.use ? bold(usage) : sh.tap(name, name)) + " ".repeat(Math.max(2, 15 - usage.length)) + c.text + "\n");
      }
      sh.io.print(dim("Tab completes a name, the up arrow brings back a line, Esc leaves the terminal.") + "\n");
    },
  },
  latest: {
    text: "the newest approved kernel",
    async run(sh) {
      let any = false;
      for (const a of ARCHES) {
        const krel = (await sh.io.text(`/LATEST-${a}`))?.text.trim();
        if (!krel) continue;
        any = true;
        const path = `/${krel}/${a}`;
        if (!KIT.test(path)) throw new Error(`LATEST-${a} holds no kernel name`);
        sh.io.print(`${a}  ${sh.tap(path, { verb: "cd", path }, "ls")}\n`);
      }
      if (!any) sh.io.print("No kernel is approved yet. Come back soon.\n");
    },
  },
  ls: {
    use: "[FOLDER]", arg: "any", text: "what is in a folder",
    async run(sh, arg) {
      const path = resolve(sh.cwd, arg), files = await sh.list(path);
      if (!files) {
        const e = await sh.find(path);
        if (!e) throw new Oops(await sh.missing(arg ?? path, path));
        return sh.show(parent(path), e);
      }
      if (path !== "/") sh.io.print(`${"".padStart(8)}  ${sh.tap("../", { verb: "cd", path: parent(path) }, "ls")}\n${sh.io.roomy ? "\n" : ""}`);
      if (!files.length) sh.io.print("This folder is empty.\n");
      for (const e of files) sh.show(path, e);
    },
  },
  cd: {
    use: "FOLDER", arg: "dir", text: "go to a folder; cd .. goes back",
    async run(sh, arg = "/") {
      const path = resolve(sh.cwd, arg);
      if (!(await sh.list(path))) {
        if (await sh.find(path)) throw new Oops(`${arg} is a file. Try: ${isText(path) ? "cat" : "download"} ${arg}`);
        throw new Oops(await sh.missing(arg, path));
      }
      sh.cwd = path;
      sh.io.moved(path);
    },
  },
  pwd: { text: "where you are", async run(sh) { sh.io.print(sh.cwd + "\n"); } },
  cat: {
    use: "FILE", arg: "any", text: "read a text file",
    async run(sh, arg) {
      const { path, e } = await sh.file("cat", arg);
      if (!isText(e.name)) throw new Oops(`${e.name} is not text. Try: download ${arg}`);
      const got = await sh.io.text(path, MAX_BYTES);
      if (!got) throw new Oops(`${arg} is gone.`);
      const lines = clean(got.text).replace(/\n$/, "").split("\n");
      sh.io.print(lines.slice(0, MAX_LINES).join("\n") + "\n");
      if (got.cut || lines.length > MAX_LINES)
        sh.io.print(dim(`Only the first ${Math.min(lines.length, MAX_LINES)} lines. For all of it: download ${arg}`) + "\n");
    },
  },
  download: {
    use: "FILE", arg: "any", text: "save a file on your device",
    async run(sh, arg) {
      const { path, e } = await sh.file("download", arg);
      sh.io.download(path);
      sh.io.print(`Your browser saves ${e.name} (${human(e.size)}).\n`);
      if (KIT.test(parent(path))) sh.io.print(`To check it: ${sh.tap(`verify\u00a0${e.name}`, { verb: "verify", path })}\n`);
    },
  },
  verify: {
    use: "FILE", arg: "any", text: "the commands that check a file",
    async run(sh, arg) {
      const { path, e } = await sh.file("verify", arg);
      const kit = KIT.exec(parent(path));
      if (!kit) throw new Oops(`${e.name} is not part of a kernel release, so nobody signed it.`);
      const [, krel, arch] = kit, dir = parent(path);
      const lists = [
        [`SHA256SUMS-${arch}`, `approve.yml@refs/tags/k${krel}-${arch}`],
        [`BUILD-SHA256SUMS-${arch}`, "build.yml@refs/heads/main"],
      ];
      let found;
      for (const [list, signer] of lists) {
        if (e.name === list || e.name === list + ".bundle") found = { list, signer };
        else if ((await sh.io.text(join(dir, list)))?.text.split("\n").some((l) => l.slice(66) === e.name)) found = { list, signer, member: true };
        if (found) break;
      }
      if (!found) throw new Oops(`No signed list names ${e.name}. Do not trust it.`);
      const { list, signer, member } = found, url = `${sh.origin}${dir}`;
      const cmd = [
        `curl -fsS -O ${url}/${list} -O ${url}/${list}.bundle`,
        `cosign verify-blob --bundle ${list}.bundle --certificate-identity https://github.com/${REPO}/.github/workflows/${signer} --certificate-oidc-issuer ${ISSUER} ${list}`,
      ];
      if (member) cmd.push(`grep '  ${e.name}$' ${list} | sha256sum -c`);
      sh.copied = { name: e.name, text: cmd.join(" &&\n") + "\n" };
      sh.io.print(`Run this in your own terminal${member ? `, where ${e.name} is` : ""}. It needs cosign.\n\n${sh.copied.text}\n`);
      sh.io.print(`${sh.tap("copy", "copy")} puts it on your clipboard.\n`);
    },
  },
  copy: {
    text: "copy what verify printed",
    async run(sh) {
      if (!sh.copied) throw new Oops("Nothing to copy yet. First: verify FILE");
      await sh.io.copy(sh.copied.text);
      sh.io.print(`Copied: the check of ${sh.copied.name}.\n`);
    },
  },
  clear: { text: "an empty screen", async run(sh) { sh.io.clear(); } },
};
