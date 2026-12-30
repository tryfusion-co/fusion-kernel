#!/usr/bin/env node
// The page's commands and its line editor (web/shell.js, web/line.js), without a browser or a network.
import assert from "node:assert/strict";
import { Shell, clean, human, resolve } from "../web/shell.js";
import { Line } from "../web/line.js";

const K = "7.3.11-fusion1", IMG = `linux-image-${K}_${K}_amd64.deb`, SRC = "linux-7.3.11.tar.xz", h = "a".repeat(64);
const files = {
  "/README.txt": "hello\n", "/LATEST-amd64": K + "\n",
  [`/${K}/amd64/${IMG}`]: "image", [`/${K}/amd64/${SRC}`]: "source", [`/${K}/amd64/stray.deb`]: "?",
  [`/${K}/amd64/SHA256SUMS-amd64`]: `${h}  ${IMG}\n`, [`/${K}/amd64/BUILD-SHA256SUMS-amd64`]: `${h}  ${IMG}\n${h}  ${SRC}\n`,
  "/evil.txt": "a\x1b]0;x\x07b\u009b31mc\r\n", "/long.txt": "x\n".repeat(1000),
};
function make(cwd = "/") {
  const got = { out: "", down: [], copied: null, moved: [] };
  const sh = new Shell({
    async list(path) {
      const pre = path === "/" ? "/" : path + "/", names = new Map();
      for (const [f, text] of Object.entries(files)) if (f.startsWith(pre)) {
        const [name, ...more] = f.slice(pre.length).split("/");
        names.set(name, { name, dir: more.length > 0, size: text.length });
      }
      return names.size ? [...names.values()] : null;
    },
    text: async (path) => (path in files ? { text: files[path], cut: false } : null),
    print: (s) => { got.out += s; }, download: (p) => got.down.push(p), copy: async (s) => { got.copied = s; },
    clear() {}, moved: (p) => got.moved.push(p),
  }, "https://kernel.example", cwd);
  return { sh, got, async run(...lines) { got.out = ""; for (const l of lines) await sh.run(l); return got.out.replace(/\x1b\[[\d;]*m/g, ""); } };
}
const tests = {
  "paths"() {
    for (const [cwd, arg, want] of [["/", "./a", "/a"], ["/a/b", "..", "/a"], ["/a", "../../..", "/"], ["/a", "/b//c/", "/b/c"],
      ["/a", "~", "/"], ["/a", ".", "/a"], ["/a", undefined, "/a"]]) assert.equal(resolve(cwd, arg), want);
  },
  "sizes"() {
    assert.deepEqual([0, 1023, 1024, 300_000, 165_000_000, 1_048_575, 3e9].map(human), ["0 B", "1023 B", "1.0 KiB", "293 KiB", "157 MiB", "1.0 MiB", "2.8 GiB"]);
  },
  async "walk and download"() {
    const t = make();
    assert.match(await t.run("ls"), /7\.3\.11-fusion1\/\n/);
    await t.run(`cd ./${K}`, "cd amd64/");
    assert.equal(await t.run("pwd"), `/${K}/amd64\n`);
    await t.run(`download ${IMG}`);
    assert.deepEqual(t.got.down, [`/${K}/amd64/${IMG}`]);
    assert.deepEqual(t.got.moved, [`/${K}`, `/${K}/amd64`]);
    await t.run("cd");
    assert.equal(t.sh.cwd, "/");
  },
  async "a tap types the shortest name, also after a cd"() {
    const t = make();
    await t.run("ls");
    assert.deepEqual(t.sh.tapped(K + "/"), [`cd ${K}`, "ls"]);
    assert.deepEqual(t.sh.tapped("README.txt"), ["cat README.txt"]);
    await t.run(`ls ${K}/amd64`);
    assert.deepEqual(t.sh.tapped(IMG), [`download ${K}/amd64/${IMG}`]);
    await t.run(`cd ${K}`);
    assert.deepEqual(t.sh.tapped("README.txt"), ["cat /README.txt"]);
    assert.equal(t.sh.tapped("nothing"), undefined);
  },
  async "latest"() {
    const t = make();
    assert.equal(await t.run("latest"), `amd64  /${K}/amd64\n`);
    assert.deepEqual(t.sh.tapped(`/${K}/amd64`), [`cd ${K}/amd64`, "ls"]);
    t.sh.io.text = async () => null;
    assert.match(await t.run("latest"), /No kernel is approved yet/);
    t.sh.io.text = async () => ({ text: "../../x" });
    assert.match(await t.run("latest"), /did not work/);
  },
  async "verify names the right signer"() {
    const t = make(`/${K}/amd64`);
    const image = await t.run(`verify ${IMG}`), W = "https://github.com/tryfusion-co/fusion-kernel/.github/workflows";
    assert.ok(image.includes(`${W}/approve.yml@refs/tags/k${K}-amd64 `));
    assert.ok(image.includes(`https://kernel.example/${K}/amd64/SHA256SUMS-amd64.bundle`));
    await t.run("copy");
    assert.ok(t.got.copied.endsWith(`grep '  ${IMG}$' SHA256SUMS-amd64 | sha256sum -c\n`));
    assert.ok((await t.run(`verify ${SRC}`)).includes(`${W}/build.yml@refs/heads/main `));
    assert.ok(!(await t.run("verify SHA256SUMS-amd64")).includes("grep"));
    assert.match(await t.run("verify stray.deb"), /Do not trust it/);
    assert.match(await t.run("verify /README.txt"), /nobody signed it/);
  },
  async "mistakes get a kind answer"() {
    const t = make();
    for (const [line, want] of [["lss", /Did you mean ls\?/], ["qqqqqq", /Type help/], ["sudo ls", /No need/], ["cat", /Which file/],
      ["cat REDME.txt", /Did you mean README\.txt\?/], [`cat ${K}`, /is a folder/], ["cd README.txt", /is a file/], ["cd nope/x", /no nope\/x here/],
      [`cat ${K}/amd64/${IMG}`, /is not text/], ["download a b", /one name/], ["download -x a", /no options/], ["copy", /Nothing to copy/],
      ["constructor", /do not know/], ["__proto__", /do not know/], ["", /^$/], ["ls -la", /README/], ["ls README.txt", /README/], ["ls zzz", /There is no zzz/]])
      assert.match(await t.run(line), want, line);
    t.sh.io.list = async () => { throw new Error("offline"); };
    assert.match(await t.run("ls"), /did not work: offline/);
  },
  async "a file cannot steer the terminal"() {
    const t = make();
    await t.run("cat evil.txt");
    assert.equal(t.got.out, "a\ufffd]0;x\ufffdb\ufffd31mc\n");
    assert.equal(clean("a\tb\n"), "a\tb\n");
    assert.match(await t.run("cat long.txt"), /Only the first 400 lines/);
  },
  async "Tab"() {
    const t = make(), c = async (l) => { const r = await t.sh.complete(l); return r.choices ?? r.line; };
    assert.equal(await c("dow"), "download ");
    assert.equal(await c("cat REA"), "cat README.txt ");
    assert.equal(await c("cd 7"), `cd ${K}/`);
    assert.equal(await c("cd REA"), "cd REA");
    assert.equal(await c(`download ${K}/amd64/linux-i`), `download ${K}/amd64/${IMG} `);
    assert.deepEqual(await c("c"), ["cd", "cat", "copy", "clear"]);
    assert.equal(await c("pwd x"), "pwd x");
    assert.equal(await c("zz x"), "zz x");
    assert.equal(await c("cd zz/"), "cd zz/");
  },
  "line editor"() {
    // A small screen that knows the codes line.js writes.
    const cols = 10, rows = [[]];
    let r = 0, x = 0;
    const write = (s) => {
      for (const [t, n, c] of s.matchAll(/\x1b\[(\d*)([AJC])|[^\x1b]/g)) {
        if (c === "A") r -= n || 1; else if (c === "C") x += +n || 1; else if (c === "J") { rows.length = r + 1; rows[r].length = x; }
        else if (t === "\r") x = 0; else if (t === "\n") rows[++r] ??= [];
        else { if (x === cols) { x = 0; rows[++r] ??= []; } rows[r][x++] = t; }
      }
    };
    const l = new Line(write, () => cols, () => ({ plain: "/ $ ", shown: "/ $ " }));
    const see = (text, cy, cx) => { assert.equal(rows.map((q) => q.join("")).join("|"), text); assert.deepEqual([r, x], [cy, cx]); };
    l.start(); see("/ $ ", 0, 4);
    for (const k of "abcdef") l.key(k);
    see("/ $ abcdef|", 1, 0);
    l.key("gh"); see("/ $ abcdef|gh", 1, 2);
    l.key("\x01"); see("/ $ abcdef|gh", 0, 4);
    l.key("X"); see("/ $ Xabcde|fgh", 0, 5);
    l.key("\x7f"); l.key("\x05"); l.key("\x7f"); l.key("\x7f"); see("/ $ abcdef|", 1, 0);
    l.key("\x17"); see("/ $ ", 0, 4);
    l.key("one\x1b\u00e9"); assert.equal(l.text, "one");
    assert.equal(l.finish(), "one"); l.start();
    l.key("two"); l.finish(); l.start(); l.key("dr");
    for (const [k, want] of [["\x1b[A", "two"], ["\x1b[A", "one"], ["\x1b[A", "one"], ["\x1b[B", "two"], ["\x1b[B", "dr"], ["\x1b[B", "dr"], ["\x1b[Z", "dr"]]) {
      l.key(k); assert.equal(l.text, want);
    }
    l.finish("^C"); assert.equal(l.past.length, 2);
  },
};
for (const [name, test] of Object.entries(tests)) {
  try { await test(); } catch (e) { console.error(`${name}: ${e.stack}`); process.exitCode = 1; }
}
console.log(`${Object.keys(tests).length} tests`);
