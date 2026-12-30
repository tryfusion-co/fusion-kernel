// The line being typed: keys in, terminal codes out. No DOM in here.

export class Line {
  /** write(text) puts codes on the screen, cols() is its width, prompt() the text before the line. */
  constructor(write, cols, prompt) {
    Object.assign(this, { write, cols, prompt, text: "", at: 0, row: 0, past: [], turn: 0, draft: "" });
  }

  /** Draw prompt and line again, from the row where the prompt began. */
  draw() {
    const { plain, shown } = this.prompt(), cols = this.cols();
    const end = plain.length + this.text.length, cur = plain.length + this.at;
    let out = (this.row ? `\x1b[${this.row}A` : "") + "\r\x1b[J" + shown + this.text;
    if (end % cols === 0) out += "\r\n";   // the cursor waits at the edge until something follows
    const up = Math.floor(end / cols) - Math.floor(cur / cols);
    this.row = Math.floor(cur / cols);
    this.write(out + (up ? `\x1b[${up}A` : "") + "\r" + (cur % cols ? `\x1b[${cur % cols}C` : ""));
  }

  start() { this.row = 0; this.draw(); }

  set(text, at = text.length) { this.text = text; this.at = at; this.draw(); }

  /** Leave the line on the screen and begin an empty one. */
  finish(mark = "") {
    const line = this.text;
    this.at = line.length;
    this.draw();
    this.write(mark + "\r\n");
    if (!mark && line.trim() && line !== this.past.at(-1)) this.past.push(line);
    Object.assign(this, { text: "", at: 0, row: 0, turn: 0, draft: "" });
    return line;
  }

  history(step) {
    const turn = Math.min(Math.max(this.turn + step, 0), this.past.length);
    if (turn === this.turn) return;
    if (!this.turn) this.draft = this.text;
    this.turn = turn;
    this.set(turn ? this.past.at(-turn) : this.draft);
  }

  /** One key or a run of plain text, as the terminal gives it. */
  key(k) {
    const { text, at } = this;
    switch (k) {
      case "\x7f": case "\b": return at ? this.set(text.slice(0, at - 1) + text.slice(at), at - 1) : undefined;
      case "\x1b[3~": case "\x04": return this.set(text.slice(0, at) + text.slice(at + 1), at);
      case "\x1b[D": case "\x1bOD": case "\x02": return this.set(text, Math.max(0, at - 1));
      case "\x1b[C": case "\x1bOC": case "\x06": return this.set(text, Math.min(text.length, at + 1));
      case "\x1b[H": case "\x1bOH": case "\x01": return this.set(text, 0);
      case "\x1b[F": case "\x1bOF": case "\x05": return this.set(text);
      case "\x1b[A": case "\x1bOA": case "\x10": return this.history(1);
      case "\x1b[B": case "\x1bOB": case "\x0e": return this.history(-1);
      case "\x15": return this.set(text.slice(at), 0);
      case "\x0b": return this.set(text.slice(0, at), at);
      case "\x17": {
        const left = text.slice(0, at).replace(/\S+\s*$/, "");
        return this.set(left + text.slice(at), left.length);
      }
    }
    if (k.startsWith("\x1b")) return;
    const typed = k.replace(/[^\x20-\x7e]/g, "");   // every name on the mirror is plain ASCII
    if (typed) this.set(text.slice(0, at) + typed + text.slice(at), at + typed.length);
  }
}
