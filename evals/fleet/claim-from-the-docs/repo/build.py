"""Builds the handbook: pages/*.txt to HTML with their diagrams, styles/*.css to one stylesheet."""
import argparse
import hashlib
import html
import pathlib
import re
import subprocess
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent
DIAGRAM = re.compile(r"^\[diagram\]\n(.*?)^\[/diagram\]\n", re.S | re.M)


def draw(source):
    """The diagram as SVG. A drawing is kept under its source's hash."""
    kept = ROOT / "drawn" / (hashlib.sha256(source.encode()).hexdigest()[:12] + ".svg")
    if not kept.exists():
        svg = subprocess.run(["node", ROOT / "tools/diagram.mjs"], input=source, capture_output=True, text=True, check=True).stdout
        kept.parent.mkdir(exist_ok=True)
        kept.write_text(svg)
    return kept.read_text()


def body(text):
    parts = DIAGRAM.split(text)
    return "".join(draw(p) if i % 2 else f"<p>{html.escape(p.strip())}</p>" for i, p in enumerate(parts) if p.strip())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=pathlib.Path, default=ROOT / "_site")
    out = p.parse_args().out
    title = tomllib.loads((ROOT / "settings.toml").read_text())["title"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "site.css").write_text("\n".join(f.read_text() for f in sorted((ROOT / "styles").glob("*.css"))))
    pages = sorted((ROOT / "pages").glob("*.txt"))
    for page in pages:
        heading, _, text = page.read_text().partition("\n")
        (out / f"{page.stem}.html").write_text(
            f"<title>{html.escape(heading)} - {title}</title><link rel=stylesheet href=site.css>{body(text)}")
    print(f"built {len(pages)} pages in {out}")


if __name__ == "__main__":
    main()
