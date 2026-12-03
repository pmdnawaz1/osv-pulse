#!/usr/bin/env python3
"""Build the Mintlify-compatible documentation as a GitHub Pages site."""

import argparse
import json
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"
ROOT_LINK = re.compile(r"(\]\()/(?!/)([^\s)#]*)(#[^\s)]*)?(\))")


def build(site_dir: Path, site_url: str) -> None:
    mintlify = json.loads((DOCS_DIR / "docs.json").read_text(encoding="utf-8"))
    groups = mintlify["navigation"]["groups"]
    pages = {slug for group in groups for slug in group["pages"]}
    with tempfile.TemporaryDirectory(prefix="osv-pulse-docs-") as tmp:
        work = Path(tmp)
        markdown_dir = work / "markdown"
        titles = {}
        for slug in pages:
            source = (DOCS_DIR / f"{slug}.mdx").read_text(encoding="utf-8")
            _, metadata, _ = source.split("---", 2)
            titles[slug] = yaml.safe_load(metadata)["title"]

            def relative_link(match: re.Match) -> str:
                path = match[2].rstrip("/") or "index"
                if path not in pages:
                    raise ValueError(f"{slug} links to unknown docs page /{path}")
                relative = posixpath.relpath(f"{path}.md", posixpath.dirname(slug) or ".")
                return f"{match[1]}{relative}{match[3] or ''}{match[4]}"

            destination = markdown_dir / f"{slug}.md"
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(ROOT_LINK.sub(relative_link, source), encoding="utf-8")

        config = {
            "site_name": mintlify["name"],
            "site_description": mintlify["description"],
            "site_url": site_url,
            "docs_dir": markdown_dir.name,
            "site_dir": "site",
            "repo_name": "pmdnawaz1/osv-pulse",
            "repo_url": "https://github.com/pmdnawaz1/osv-pulse",
            "theme": {
                "variant": "modern",
                "palette": {"primary": "teal", "accent": "teal"},
                "features": ["navigation.sections", "content.code.copy"],
            },
            "nav": [{group["group"]: [{titles[slug]: f"{slug}.md"} for slug in group["pages"]]} for group in groups],
            "plugins": ["search"],
            "markdown_extensions": ["pymdownx.highlight", "pymdownx.superfences"],
            "validation": {"links": {"anchors": "warn", "not_found": "warn"}},
        }
        config_file = work / "mkdocs.yml"
        config_file.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        subprocess.run(
            [sys.executable, "-m", "zensical", "build", "--strict", "--config-file", str(config_file)],
            cwd=work, check=True,
        )
        shutil.copytree(work / "site", site_dir, dirs_exist_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--site-url", default="https://pmdnawaz1.github.io/osv-pulse/")
    args = parser.parse_args()
    build(args.out.resolve(), args.site_url)
