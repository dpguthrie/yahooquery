"""Build current and archived documentation in one read-only GitHub Pages job."""

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import yaml
from mkdocs.commands.build import build
from mkdocs.config import load_config
from mkdocs.utils import clean_directory
from packaging.version import Version

from yahooquery import __version__

DOCS = Path(__file__).resolve().parent
SITE = DOCS / "site"
ARCHIVE = "6761cf8181f2311278caab4f7ef841235f08d716"  # v2.4.1


def extract_revision(folder, revision, *paths):
    snapshot = subprocess.check_output(
        ["git", "archive", "--format=zip", revision, *paths],
        cwd=DOCS.parent,
    )
    with ZipFile(BytesIO(snapshot)) as archive:
        archive.extractall(folder)


def build_archive(folder, url, latest):
    extract_revision(folder, ARCHIVE, "docs/docs", "docs/mkdocs.yml")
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
    config.extra["latest"] = latest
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


def previous_series(current):
    """Select the last stable release of each earlier series on this branch."""
    tags = subprocess.check_output(
        ["git", "tag", "--merged", "HEAD", "--list", "v*"], cwd=DOCS.parent, text=True
    )
    releases = {}
    for tag in tags.splitlines():
        if re.fullmatch(r"v[0-9]+[.][0-9]+[.][0-9]+", tag):
            version = Version(tag)
            series = version.release[:2]
            if (3, 0) <= series < current:
                releases[series] = max(version, releases.get(series, version))
    if current > (3, 0) and (3, 0) not in releases:
        raise RuntimeError(
            "The documentation build requires release tags and full history"
        )
    for series in sorted(releases, reverse=True):
        yield ".".join(map(str, series)), f"v{releases[series]}"


def build_release(series, tag):
    # Each release's hooks must inspect its own package in a fresh interpreter.
    with tempfile.TemporaryDirectory() as folder:
        extract_revision(folder, tag, "yahooquery", "docs")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "mkdocs",
                "build",
                "--strict",
                "-f",
                "docs/mkdocs.yml",
                "-d",
                str(SITE / series),
            ],
            cwd=folder,
            check=True,
        )
    first_line = (SITE / series / "llms.txt").read_text().splitlines()[0]
    if first_line != f"# yahooquery {tag[1:]}":
        raise RuntimeError(f"Incorrect API reference for {tag}")


def main():
    logging.basicConfig(level=logging.INFO)
    clean_directory(str(SITE))
    series = Version(__version__).release[:2]
    latest = ".".join(map(str, series))
    current = load_config(
        str(DOCS / "mkdocs.yml"), strict=True, site_dir=str(SITE / latest)
    )
    root = current.site_url
    build(current)
    versions = [
        {"version": latest, "title": f"{latest} (latest)", "aliases": ["latest"]}
    ]
    for name, tag in previous_series(series):
        build_release(name, tag)
        versions.append({"version": name, "title": f"{name} (archive)", "aliases": []})
    with tempfile.TemporaryDirectory() as folder:
        build_archive(Path(folder), root + "2.x/", latest)
    versions.append({"version": "2.x", "title": "2.x (archive)", "aliases": []})
    (SITE / "versions.json").write_text(json.dumps(versions))
    # Existing unversioned bookmarks belong to 2.x, including heading fragments.
    for page in (SITE / "2.x").rglob("index.html"):
        if page.parent != SITE / "2.x":
            redirect(SITE / page.parent.relative_to(SITE / "2.x"), page.parent)
    redirect(SITE, SITE / latest)
    redirect(SITE / "latest", SITE / latest)
    links = ["# yahooquery", ""]
    for entry in versions:
        name = entry["version"]
        audience = (
            "Ticker, Screener and Research"
            if name == "2.x"
            else "yq.Client and yq.AsyncClient"
        )
        links.append(f"- [{entry['title']} for {audience}]({root}{name}/llms.txt)")
    (SITE / "llms.txt").write_text("\n".join(links) + "\n")


if __name__ == "__main__":
    main()
