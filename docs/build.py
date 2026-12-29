"""Build both documentation versions in one read-only GitHub Pages job."""

import json
import logging
import os
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import yaml
from mkdocs.commands.build import build
from mkdocs.config import load_config
from mkdocs.utils import clean_directory

DOCS = Path(__file__).resolve().parent
SITE = DOCS / "site"
ARCHIVE = "6761cf8181f2311278caab4f7ef841235f08d716"  # v2.4.1


def build_archive(folder, url):
    snapshot = subprocess.check_output(
        ["git", "archive", "--format=zip", ARCHIVE, "docs/docs", "docs/mkdocs.yml"],
        cwd=DOCS.parent,
    )
    with ZipFile(BytesIO(snapshot)) as archive:
        archive.extractall(folder)
    # Reuse the original navigation without loading old plugins or running YAML tags.
    old_config = (folder / "docs/mkdocs.yml").read_text()
    old_config = old_config.replace("alternative.ipynb", "alternative.md")
    nav = yaml.load(old_config, Loader=yaml.BaseLoader)["nav"]
    source = folder / "docs/docs"
    (source / "CNAME").unlink()
    home = source / "index.md"
    text = home.read_text().replace("https://yahooquery.dpguthrie.com", url)
    text = text.replace("Python 2.7, 3.5+", "Python 3.9 or later for 2.4.1")
    guide = source / "guide/index.md"
    guide.write_text(
        "".join(
            line
            for line in guide.read_text().splitlines(keepends=True)
            if not line.startswith("- [currency_converter]")
        )
    )
    home.write_text(
        text.replace(
            "yahooquery[premium]</span>", "'yahooquery[premium]==2.4.1'</span>"
        ).replace("install yahooquery</span>", "install yahooquery==2.4.1</span>")
    )
    # Render the saved outputs without executing an old notebook or its dependencies.
    notebook = json.loads((source / "alternative.ipynb").read_text())
    parts = ["# Alternatives", "[Download the original notebook](alternative.ipynb)"]
    for cell in notebook["cells"]:
        body = "".join(cell["source"])
        if cell["cell_type"] == "markdown":
            parts.append(body)
            continue
        parts.append(f"```python\n{body}\n```")
        for output in cell["outputs"]:
            value = output.get("text") or output["data"]["text/plain"]
            parts.append("```text\n" + "".join(value) + "\n```")
    (source / "alternative.md").write_text("\n\n".join(parts))
    config = load_config(
        str(DOCS / "mkdocs.yml"),
        docs_dir=str(source),
        site_dir=str(SITE / "2.x"),
        site_url=url,
        site_name="yahooquery 2.x",
        not_in_nav="contact.md\nhelp.md",
        strict=True,
        nav=nav,
        extra_css=["css/termynal.css"],
        extra_javascript=["js/termynal.js", "js/custom.js"],
    )
    config.extra["archive"] = "2.4.1"
    build(config)


def redirect(source, target):
    assert (target / "index.html").is_file()
    source.mkdir(parents=True, exist_ok=True)
    href = os.path.relpath(target, source) + "/"
    (source / "index.html").write_text(
        '<!doctype html><html lang="en"><title>yahooquery documentation</title>'
        f'<script>location.replace("{href}" + location.search + location.hash)</script>'
        f'<meta http-equiv="refresh" content="0; url={href}">'
        f'<a href="{href}">Open yahooquery documentation</a></html>'
    )


def main():
    logging.basicConfig(level=logging.INFO)
    clean_directory(str(SITE))
    current = load_config(
        str(DOCS / "mkdocs.yml"), strict=True, site_dir=str(SITE / "3.0")
    )
    root = current.site_url.removesuffix("3.0/")
    build(current)
    with tempfile.TemporaryDirectory() as folder:
        build_archive(Path(folder), root + "2.x/")
    versions = [
        {"version": "3.0", "title": "3.0 (latest)", "aliases": ["latest"]},
        {"version": "2.x", "title": "2.x (archive)", "aliases": []},
    ]
    (SITE / "versions.json").write_text(json.dumps(versions))
    # Existing unversioned bookmarks belong to 2.x, including heading fragments.
    for page in (SITE / "2.x").rglob("index.html"):
        if page.parent != SITE / "2.x":
            redirect(SITE / page.parent.relative_to(SITE / "2.x"), page.parent)
    redirect(SITE, SITE / "3.0")
    redirect(SITE / "latest", SITE / "3.0")
    (SITE / "llms.txt").write_text(
        "# yahooquery\n\n"
        f"- [3.0 for Client and AsyncClient]({root}3.0/llms.txt)\n"
        f"- [2.x archive for Ticker, Screener and Research]({root}2.x/llms.txt)\n"
    )


if __name__ == "__main__":
    main()
