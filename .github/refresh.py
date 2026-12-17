"""Refresh marked README sections from public sources using Python 3, gh and curl."""
import base64
import html
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

HOME = "https://github.com/jasrasr"


def run(*args):
    return subprocess.check_output(args, timeout=60).decode("utf-8")


def api(path):
    return json.loads(run("gh", "api", "repos/jasrasr/" + path))


def label(value):
    text = " ".join(html.unescape(value).split())[:110]
    return re.sub(r"([\\\[\]*_\x60~|])", r"\\\1", html.escape(text, quote=False))


def posts():
    url = "https://jasonlamb.me/wp-json/wp/v2/posts?per_page=4&_fields=title,link,date"
    items = json.loads(run("curl", "-fsS", "--retry", "2", "--max-time", "15", url))
    rows = []
    for item in items:
        link = urlsplit(item["link"])
        if link.scheme != "https" or link.netloc != "jasonlamb.me":
            raise ValueError("Unexpected WordPress host")
        path = quote(link.path, safe="/%-._")
        date = item["date"][:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError("Unexpected date")
        rows.append(f"- {date} · [{label(item['title']['rendered'])}](https://jasonlamb.me{path})")
    if not rows:
        raise ValueError("Empty WordPress feed")
    return {"posts": "\n".join(rows)}


def daily():
    pages = json.loads(run("gh", "api", "--paginate", "--slurp",
                           "users/jasrasr/repos?type=owner&per_page=100"))
    repos = [r for page in pages for r in page if not r["private"] and not r["fork"]
             and r["owner"]["login"] == "jasrasr" and not r["name"].lower().startswith("altronic-llc-")]
    if not repos:
        raise ValueError("Empty public inventory")
    stars = sum(r["stargazers_count"] for r in repos)
    forks = sum(r["forks_count"] for r in repos)
    active = [r for r in repos if not r["archived"] and r["pushed_at"]
              and r["name"] not in ("jasrasr", ".github")]
    recent = sorted(active, key=lambda r: r["pushed_at"], reverse=True)[:5]
    projects = [f"- {r['pushed_at'][:10]} · [{label(r['name'])}]({r['html_url']})"
                + (f" · {r['language']}" if r['language'] else "") for r in recent]
    releases = []
    for repo in repos:
        name = repo["name"]
        for release in api(f"{name}/releases?per_page=30"):
            if release["draft"] or not release["published_at"]:
                continue
            tag = release["tag_name"]
            url = f"{HOME}/{name}/releases/tag/{quote(tag, safe='')}"
            releases.append((release["published_at"], f"[{label(name)} {label(tag)}]({url})"))
    latest = [f"- {date[:10]} · {link}" for date, link in sorted(releases, reverse=True)[:4]]
    return {
        "stats": f"**{len(repos)} public repositories** · **{stars} star{'s' if stars != 1 else ''}** · **{forks} fork{'s' if forks != 1 else ''}**\n\n"
                 "Personal repositories only. Excludes forks and work projects.",
        "projects": "\n".join(projects) or "No recent pushes.",
        "releases": "\n".join(latest) or "No public releases yet.",
    }


def version(repo, path, pattern):
    data = api(f"{repo}/contents/{path}")
    source = base64.b64decode(data["content"]).decode("utf-8-sig")
    return re.search(pattern, source, re.M | re.I)[1]


def weekly():
    modules = []
    for entry in api("powershell/contents/Modules"):
        name = entry["name"]
        if entry["type"] != "dir" or not re.fullmatch(r"[\w.-]+", name):
            continue
        path = f"Modules/{name}/{name}.psd1"
        ver = version("powershell", path, r"""^\s*ModuleVersion\s*=\s*['"]([\d.]+)['"]""")
        modules.append(f"- [{label(name)}]({entry['html_url']}) · v{ver}")
    plugins = []
    for repo, title in [("jl-wp-plugins-pack", "JL WP Plugins Pack"), ("jl-wp-updater", "JL WP Updater")]:
        ver = version(repo, repo + ".php", r"^\s*\*?\s*Version:\s*([\d.]+)")
        plugins.append(f"- [{title}]({HOME}/{repo}) · v{ver}")
    if not modules:
        raise ValueError("No module manifests found")
    return {"modules": "\n".join(modules[:5]), "plugins": "\n".join(plugins)}


def replace(text, key, value):
    start, end = (f"<!-- {key}:{side} -->" for side in ("start", "end"))
    if text.count(start) != 1 or text.count(end) != 1 or text.index(start) >= text.index(end):
        raise ValueError(f"Invalid markers for {key}")
    return text.split(start)[0] + start + "\n" + value + "\n" + end + text.split(end)[1]


if __name__ == "__main__":
    readme = Path("README.md")
    text = readme.read_text(encoding="utf-8")
    failed = False
    for source in [daily, posts] + ([weekly] if "--weekly" in sys.argv else []):
        try:
            updates = source()
        except (subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
            print(f"::warning::Keeping previous data for {source.__name__} ({type(error).__name__})")
            failed = True
            continue
        for key, value in updates.items():
            text = replace(text, key, value)
    readme.write_text(text, encoding="utf-8")
    sys.exit(int(failed))
