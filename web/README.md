# The page of our own host

`https://kernel.tryfusion.co` shows its folders as a terminal in the browser: `ls`, `cd`, `cat`, `download`, `verify`,
`latest`. A click or a tap on an underlined name does what typing does.

**It is a make-believe shell.** It runs in the browser only. It reads the pages of the folders and the text files that
anybody can read, and sends nothing that is typed. There is no shell on the server.

**The list is the page.** Caddy writes each folder as a table of plain links (`listing.html`). The terminal reads that
same table, so there is no second list to keep right. Without JavaScript, or when the terminal cannot start, the table
is what you see; screen readers always have it, and "Plain list" shows it to everybody. No address of a file changes.

| File | What |
|---|---|
| `listing.html` | Caddy's template for a folder |
| `shell.js` | the commands; no browser needed, tested by `tests/web-test.mjs` |
| `line.js` | the line being typed: cursor, history |
| `page.js`, `page.css` | the terminal on the page: keys, clicks, fingers |
| `install.sh` | puts it all in a folder, with [ghostty-web](https://github.com/coder/ghostty-web) (MIT) at a pinned version and sha256 |

## Install

`web/install.sh /srv/kernel-web`, and in the site's block of the Caddyfile, in place of `root` and `file_server browse`:

```
handle_path /_web/* {
	root * /srv/kernel-web/static
	encode
	header Cache-Control "public, max-age=31536000, immutable"
	file_server
}
handle {
	root * /srv/kernel
	file_server {
		browse /srv/kernel-web/listing.html
	}
}
```

The cache rules of [`mirror/`](../mirror/README.md) go inside the second `handle`. Run `install.sh` again to update; Caddy
needs no restart for that. Each version of our files has its own folder under `/_web/`, so they may be kept for a year;
old folders may be removed by hand.

## What ghostty-web 0.4.0 does not do

Look at these before a new version; `page.js` works around them.

- **The keyboards of phones.** It ignores the keys they send, so on a touch screen there is a common text field.
- **Scrolling with a finger**, and a touch that does not open the keyboard.
- **Links in the text (OSC 8).** So `page.js` reads the underlined word under the finger from the screen.
