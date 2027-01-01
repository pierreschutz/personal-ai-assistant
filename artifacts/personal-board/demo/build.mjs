// Writes the task board's demo as a plain web page:   node artifacts/personal-board/demo/build.mjs OUT
// The page is board.html as it is, in the frame claude.ai would give it, with stand-in.mjs loaded first.
// To look at it:   python3 -m http.server --directory OUT
import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import {pathToFileURL} from "node:url";

const here = import.meta.dirname, board = path.dirname(here), root = path.join(board, "../..");

const HEAD = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="description" content="A task board that reads Linear and GitHub, shown with a fictional person's data.">
<style>
body{margin:0}
#demo-bar{padding:8px max(16px,env(safe-area-inset-left));font:14px/1.4 system-ui,sans-serif;background:#24304a;color:#fff}
#demo-bar a{color:#cfe0ff}
#demo-bar a[hidden]{display:none}
#demo-note{position:fixed;left:50%;bottom:max(20px,env(safe-area-inset-bottom));transform:translateX(-50%);z-index:100;width:max-content;max-width:calc(100vw - 64px);padding:10px 14px;border-radius:8px;font:14px/1.4 system-ui,sans-serif;background:#24304a;color:#fff}
#demo-note[hidden]{display:none}
</style>
<script type="module" src="demo/stand-in.mjs"></script>
</head>
<body>
<div id="demo-bar">The task board of Bob, a personal assistant built on Claude Code. This is a demo: Alex and everything here are made up, and it is always January 27, 2027. <a id="demo-repo" hidden>How it works</a></div>
<div id="demo-note" role="status" hidden></div>
`;

export function buildDemo(out) {
  const {page, files} = JSON.parse(fs.readFileSync(path.join(board, "publish.json"), "utf8"));
  fs.mkdirSync(path.join(out, "demo"), {recursive: true});
  fs.writeFileSync(path.join(out, "index.html"), `${HEAD}${fs.readFileSync(path.join(board, page), "utf8")}</body>\n</html>\n`);
  for (const [name, source] of Object.entries(files)) fs.writeFileSync(path.join(out, name), fs.readFileSync(path.join(root, source)));
  for (const name of ["alex.mjs", "stand-in.mjs"]) fs.copyFileSync(path.join(here, name), path.join(out, "demo", name));
  // The board looks for a list of project boards beside the page before it asks GitHub. Alex has none.
  fs.writeFileSync(path.join(out, "boards.json"), '{"schema": 1, "boards": []}\n');
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  if (!process.argv[2]) { console.error("usage: node artifacts/personal-board/demo/build.mjs OUT"); process.exit(2); }
  buildDemo(process.argv[2]);
  console.log(`demo written to ${process.argv[2]}`);
}
