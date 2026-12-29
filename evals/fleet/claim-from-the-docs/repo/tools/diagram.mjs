// Draws a "a -> b" list as an SVG. Reads the source on stdin.
let source = "";
for await (const chunk of process.stdin) source += chunk;
const lines = source.trim().split("\n");
process.stdout.write(`<svg xmlns="http://www.w3.org/2000/svg" width="400" height="${20 * lines.length + 10}">` +
  lines.map((l, i) => `<text x="5" y="${20 * i + 20}">${l.replace(/&/g, "&amp;").replace(/>/g, "&gt;")}</text>`).join("") + "</svg>");
