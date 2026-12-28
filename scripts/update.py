#!/usr/bin/env python3
"""Collect SolidCraft plugins from GitHub into data/plugins.json.

A repository is listed when it has the `solidcraft-plugin` topic or is named in repos.txt,
and holds a SolidCraft plugin manifest (a plugin.json with an `id` and a `runtime`).
Set GITHUB_TOKEN for a higher API rate limit.
"""
import base64, json, os, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

import build_site

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")


def get(path, raw=False):
    req = urllib.request.Request(path if path.startswith("http") else API + path)
    req.add_header("Accept", "application/vnd.github.raw" if raw else "application/vnd.github+json")
    req.add_header("User-Agent", "solidcraft-plugin-hub")
    if TOKEN:
        req.add_header("Authorization", "Bearer " + TOKEN)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        if e.code in (404, 409, 451):
            return None
        raise
    return body.decode("utf-8", "replace") if raw else json.loads(body)


def search(q):
    """Every repository a GitHub search finds (forks left out), up to the 1000 it gives."""
    items = []
    for page in range(1, 11):
        res = get(f"/search/repositories?q={urllib.parse.quote(q)}&per_page=100&page={page}")
        got = res.get("items", []) if res else []
        items += got
        if len(got) < 100:
            break
    return items


def has_manifest_file(item):
    """A cheap first look, before a repository found by name gets the full check: any plugin.json?"""
    tree = get(f"/repos/{item['full_name']}/git/trees/{urllib.parse.quote(item['default_branch'])}?recursive=1")
    return any(t["path"].endswith("plugin.json") for t in (tree or {}).get("tree", []))


WORKSHOP_INDEX = "https://workshop.solidcraft.io/api/index.json"
_workshop = None


def workshop_items():
    """The SolidCraft Workshop's plugins that name their GitHub repository (read once). The page
    only links to them and finds their repositories, so the index's signature is not checked
    here; the app checks it before installing."""
    global _workshop
    if _workshop is None:
        try:
            index = get(WORKSHOP_INDEX) or {}
        except (urllib.error.URLError, ValueError) as e:
            print(f"  Workshop index: {e}", file=sys.stderr)
            index = {}
        delisted = set(index.get("delisted") or [])
        _workshop = [i for i in index.get("items", [])
                     if i.get("kind") == "plugin" and i.get("repo") and i.get("page_url") and i.get("id") not in delisted]
    return _workshop


def workshop():
    """The Workshop's plugin pages, by repository and plugin id."""
    return {(i["repo"].lower(), (i.get("id") or "").lower()): i["page_url"] for i in workshop_items()}


def listed():
    """repos.txt, the repositories with the topic, the plugins on the SolidCraft Workshop, and
    those with "solidcraft" in their name, description or README that hold a plugin.json. Lines starting with "-" in repos.txt leave a
    repository out."""
    names, skip = [], set()
    with open(os.path.join(ROOT, "repos.txt")) as f:
        for line in f:
            line = line.split("#")[0].strip()
            if line.startswith("-"):
                skip.add(line[1:].strip().lower())
            elif line:
                names.append(line)
    names += [i["full_name"] for i in search("topic:solidcraft-plugin")]
    # every plugin on the SolidCraft Workshop, by the repository it names
    names += [i["repo"] for i in workshop_items()]
    known = {n.lower() for n in names}
    for i in search("solidcraft"):
        if i["full_name"].lower() not in known | skip and not i.get("archived") and has_manifest_file(i):
            names.append(i["full_name"])
    seen, out = set(), []
    for n in names:
        if n.lower() not in seen | skip:
            seen.add(n.lower())
            out.append(n)
    return out


def manifests(repo, branch):
    """Every SolidCraft plugin manifest in the repository: one, or several in a collection."""
    tree = get(f"/repos/{repo}/git/trees/{urllib.parse.quote(branch)}?recursive=1")
    if not tree:
        return []
    paths = sorted((t["path"] for t in tree.get("tree", []) if os.path.basename(t["path"]) == "plugin.json"
                    and "node_modules" not in t["path"] and "/target/" not in t["path"]), key=len)
    out, ids = [], set()
    for p in paths[:12]:
        text = get(f"/repos/{repo}/contents/{urllib.parse.quote(p)}?ref={urllib.parse.quote(branch)}", raw=True)
        try:
            m = json.loads(text)
        except (TypeError, ValueError):
            continue
        # a plugin with code has a runtime; a theme or shader plugin only SolidCraft capabilities
        caps = m.get("capabilities") if isinstance(m, dict) else None
        sc_caps = isinstance(caps, list) and caps and all(isinstance(c, str) and re.fullmatch(r"[a-z-]+@\d+\.\d+", c) for c in caps)
        if isinstance(m, dict) and m.get("id") and (isinstance(m.get("runtime"), dict) or sc_caps) and m["id"] not in ids:
            ids.add(m["id"])  # the same plugin copied into a build folder counts once
            out.append((p, m))
    return out


IMG = re.compile(r'!\[[^\]]*\]\(\s*<?([^)\s>]+)>?[^)]*\)|<img[^>]+src="([^"]+)"', re.I)
SKIP_IMG = re.compile(r"shields\.io|badge|img\.shields|badgen|/actions/workflows/|codecov|\.svg(\?|$)"
                      r"|buymeacoffee|ko-fi|paypal|liberapay|patreon|sponsor", re.I)


def readme_image(repo, branch, folder=""):
    """The first picture in the README (of a folder, or else of the repository) that isn't a badge,
    as an absolute URL."""
    meta = folder and get(f"/repos/{repo}/readme/{urllib.parse.quote(folder)}")
    meta = meta or get(f"/repos/{repo}/readme")
    if not meta:
        return None
    text = get(meta["url"], raw=True) or ""
    base = os.path.dirname(meta["path"])
    for m in IMG.finditer(text):
        url = m.group(1) or m.group(2)
        if SKIP_IMG.search(url):
            continue
        if url.startswith(("http://", "https://")):
            return url
        path = os.path.normpath(os.path.join(base, url.lstrip("./") if url.startswith("./") else url)).lstrip("/")
        return f"https://raw.githubusercontent.com/{repo}/{branch}/{urllib.parse.quote(path)}"
    return None


# Topics that say how a plugin is built, or only that it is one: not shown as tags.
HIDDEN = {"solidcraft", "solidcraft-plugin", "plugin", "plugins", "cad-plugin", "rust", "wasm", "webassembly",
          "wasm-component", "wasi", "wit", "python", "typescript", "javascript", "agents", "cli"}
SAME = {"3d-print": "3d-printing", "3dprinting": "3d-printing", "parametric-cad": "parametric", "gear": "gears"}


def tags(topics):
    out = []
    for t in topics:
        t = SAME.get(t, t)
        if t not in HIDDEN and t not in out:
            out.append(t)
    return out


def entries(m):
    rt = m.get("runtime", {})
    out = []
    # an entry or slot given as plain text is its name
    all_entries = [e if isinstance(e, dict) else {"name": str(e)} for e in rt.get("entries") or []]
    for e in all_entries:
        slots = [s["name"] for s in e.get("slots") or [] if isinstance(s, dict) and s.get("name")]
        out.append(slots[0] if slots else e.get("name"))
    # Several entries in one menu (EasyPDM's four under "File"): the menu says nothing, the entry names do.
    if len(set(out)) < len(out):
        out = [e.get("name") for e in all_entries]
    return out


# Categories for the filter, in the order they're shown. A plugin goes in the first whose words
# turn up in its id, name, description or topics; CATEGORY_OF settles the ones words get wrong.
CATEGORIES = [
    ("Storage & organizing", r"gridfinity|opengrid|organi[sz]|storage|drawer|bins?\b"),
    ("Hardware & fasteners", r"screw|nut\b|nuts\b|insert|thread|bolt|bearing|extrusion|v-wheel|fastener|linear rail|luer"),
    ("Gears & motion", r"gear|cycloid|rack\b|pulley|cam\b"),
    ("Woodworking", r"wood|joiner|cabinet|carcass|sheet goods|timber"),
    ("CNC, laser & tubes", r"\bcnc\b|laser|dogbone|tube"),
    ("Aero & marine", r"airfoil|wing|propeller|turbine|rotor"),
    ("Analysis & simulation", r"topology|stress|simulation|\bfea\b"),
    ("Shapes & patterns", r"pattern|lattice|honeycomb|gyroid|helix|helical|voronoi|text\b|qr code|barcode"),
    ("3D printing", r"3d-print|3d print|printable|filament|mesh|stl\b|watertight|supports?\b|mould"),
    ("Import & export", r"import|export|step\b|\.ipt|parasolid|solidworks|kicad"),
    ("Workflow", r"pdm|drawing|sheet|upload|send"),
    ("Modeling tools", r"sweep|javascript|scripts?\b|trivariate"),
]
CATEGORY_OF = {
    "solidcraft-aprilcube": "3D printing",
    "filament-swatch": "3D printing",
    "mesh-check-viewer": "3D printing",
    "mesh-solidify": "3D printing",
    "helical-sketch": "Shapes & patterns",
    "iso-sheet": "Workflow",
    "makeorbit": "Workflow",
    "makeorbit-cnc-studio": "Workflow",
    "wood-joinery": "Woodworking",
    "revmesh": "Import & export",
    "stl-to-step-import": "Import & export",
    "subd-cage": "Import & export",
    "my-plugin": "Examples",
    "pick-probe": "Examples",
    "pick-probe-b": "Examples",
}
# The examples SolidCraft ships: in a copy of the app (a fork pushed as its own repository) they're
# the same examples again, not plugins of that repository's own.
EXAMPLE_IDS = {"box-importer", "job-list", "plate-maker"}


def category(p):
    if p["id"] in CATEGORY_OF:
        return CATEGORY_OF[p["id"]]
    if p.get("looks"):
        return "Themes & looks"
    words = " ".join([p["id"], p["name"], p["description"], *p["topics"]]).lower()
    return next((name for name, rx in CATEGORIES if re.search(rx, words)), "Other")


ICON_MAX = 40_000
# Anything that could run or fetch something when the SVG is opened on its own: such an icon is left out.
ICON_BAD = re.compile(r"<script|<foreignobject|<iframe|<embed|<object|\bon[a-z]+\s*=|javascript:|"
                      r"(?:href|src)\s*=\s*[\"']\s*(?:https?:|//|data:)|@import|url\(\s*[\"']?\s*(?:https?:|//)", re.I)


def icon_paths(m):
    """The icons the manifest gives its commands (x-solidcraft-icon, SolidCraft 0.44), first one first."""
    out = []
    for e in m.get("runtime", {}).get("entries", []):
        schema = e.get("input_schema") if isinstance(e.get("input_schema"), dict) else {}
        icon = schema.get("x-solidcraft-icon") or e.get("x-solidcraft-icon")
        if isinstance(icon, str) and icon.lower().endswith(".svg") and icon not in out:
            out.append(icon)
    return out


def icon(repo, branch, folder, m):
    """The plugin's first command icon as SVG text, or None when it has none or it doesn't look safe."""
    for rel in icon_paths(m):
        path = os.path.normpath(os.path.join(folder, rel)).lstrip("/")
        if path.startswith(".."):
            continue
        text = get(f"/repos/{repo}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(branch)}", raw=True)
        if text and len(text) <= ICON_MAX and "<svg" in text and not ICON_BAD.search(text):
            return text
    return None


# The release notes kept for the plugin's page: the start is enough, the page links to the rest.
NOTES_MAX = 6000

# What a plugin needs that its card can't tell, by plugin id: other programs, and systems it's
# limited to. Written by hand from each plugin's README.
NOTES = {
    "easypdm": "Needs an EasyPDM server and the EasyPDM companion program, which also makes the plugin zip for each computer.",
    "makeorbit": "Needs the MakeOrbit app, for now on macOS only (Windows is to follow).",
    "makeorbit-cnc-studio": "Needs the MakeOrbit CNC Studio app, for now on macOS only (Windows is to follow).",
    "thread-generator": "The plugin works in SolidCraft on every system. Its separate Thread Generator window (bolts, nuts, repaired 3MF) is Windows only.",
}


def permissions(m):
    """What the plugin asks SolidCraft for (and the user approves): the ones it turns on, not those
    it lists as false or empty."""
    perms = m.get("runtime", {}).get("permissions")
    return sorted(k for k, v in perms.items() if v) if isinstance(perms, dict) else []


# Repositories whose plugins are the examples in SolidCraft's own plugin guide: shown as examples,
# without the whole app's stars, release, topics and picture.
EXAMPLE_REPOS = {"tangency-labs/solidcraft"}
EXAMPLE_NOTE = ("An example from SolidCraft's own plugin guide, with its source code, for people making plugins. "
                "There is no zip: build it as the guide describes.")
GUIDE = "https://docs.solidcraft.io/dev/plugins.html"


def example_description(m):
    """The manifest's description, or what its entries say it does."""
    if m.get("description"):
        return m["description"]
    exts = [x for e in m.get("runtime", {}).get("entries", []) if e.get("kind") == "importer" for x in e.get("extensions", [])]
    if exts:
        return "Opens " + ", ".join(f".{x}" for x in exts) + " files as a new design: the importer example from SolidCraft's plugin guide."
    return "An example plugin from SolidCraft's plugin guide."


def latin(text):
    """Mostly Latin letters (English and most European languages)?"""
    letters = [c for c in text or "" if c.isalpha()]
    return not letters or sum(c < "\u0250" for c in letters) / len(letters) > 0.5


def language(text):
    """The language a non-Latin manifest is written in, as well as one can tell."""
    if re.search(r"[\u0400-\u04ff]", text):
        return "Russian" if re.search(r"[ыэёЫЭЁ]", text) else "Cyrillic"
    if re.search(r"[\u3040-\u30ff]", text):
        return "Japanese"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "Chinese"
    if re.search(r"[\uac00-\ud7af]", text):
        return "Korean"
    return None


def english(m, r):
    """Name, description and a note for the card. A manifest in another script keeps its own words in
    the plugin, but the card is in English when the repository's description is."""
    name = m.get("name") or r["name"]
    desc = m.get("description") or r.get("description") or ""
    if latin(name + desc) or not r.get("description") or not latin(r["description"]):
        return name, desc, None
    words = [w for w in re.split(r"[-_ ]+", m.get("id") or r["name"]) if w.lower() not in ("solidcraft", "plugin", "plugins")]
    english_name = " ".join(words).capitalize() if words and latin(" ".join(words)) else r["name"]
    lang = language(name + desc)
    note = f"The plugin's menu and form are in {lang} ({name})." if lang else f"The plugin's menu and form are not in English ({name})."
    return english_name, r["description"], note


def named_zip(zips, plugin_id, tag):
    """The release zip named for the plugin itself: <id>.zip or <id>-plugin.zip, with or without the
    release's version. A project that also ships other zips (an app, a source archive) lists them
    beside it, and the first zip is not always the plugin."""
    version = (tag or "").lstrip("vV")
    names = {f"{plugin_id}{plugin}{suffix}.zip".lower()
             for plugin in ("", "-plugin") for suffix in ("", f"-{version}", f"-v{version}")}
    return next((a for a in zips if a["name"].lower() in names), None)


def zip_assets(rel):
    return [a for a in (rel or {}).get("assets", []) if a["name"].lower().endswith(".zip")]


def plugin_release(releases, plugin_id):
    """The newest published release that holds this plugin's own zip. In a repository with several
    plugins, each can be released on its own, so the latest release is only one plugin's."""
    for x in sorted(releases, key=lambda x: x.get("published_at") or "", reverse=True):
        if x.get("draft") or x.get("prerelease"):
            continue
        zips = zip_assets(x)
        if named_zip(zips, plugin_id, x.get("tag_name")) or any(a["name"].lower().startswith(plugin_id.lower()) for a in zips):
            return x
    return None


def plugins(repo):
    """The repository's plugins, as cards. A collection of several gets a card per plugin, each with
    its own folder, zip (the release asset named after its id) and picture."""
    r = get(f"/repos/{repo}")
    if not r or r.get("archived") or r.get("private"):
        return []
    branch = r["default_branch"]
    found = manifests(r["full_name"], branch)
    if not found:
        print(f"  {repo}: no SolidCraft plugin manifest, skipped", file=sys.stderr)
        return []
    rel = get(f"/repos/{r['full_name']}/releases/latest")
    zips = zip_assets(rel)
    releases = []
    for page in range(1, 4):
        rels = get(f"/repos/{r['full_name']}/releases?per_page=100&page={page}") or []
        releases += rels
        if len(rels) < 100:
            break
    assets = [a for x in releases for a in x.get("assets", [])]
    # a collection of plugins may release each plugin on its own, so any release can hold the zip
    pool = [a for a in assets if a["name"].lower().endswith(".zip")] if len(found) > 1 else zips
    # a theme or shader plugin (no runtime) only with its own zip in a release: SolidCraft's own
    # examples and the forks of the app hold such manifests too
    found = [(p, m) for p, m in found
             if isinstance(m.get("runtime"), dict) or any(a["name"].lower().startswith(m["id"].lower()) for a in pool)]
    if r["full_name"].lower() not in EXAMPLE_REPOS:
        found = [(p, m) for p, m in found if m["id"] not in EXAMPLE_IDS]
    if not found:
        return []
    several = len(found) > 1
    out = []
    for path, m in found:
        folder = os.path.dirname(path)
        if os.path.basename(folder) in ("plugin", "package"):  # EasyPDM.SolidCraft/plugin: its README is one up
            folder = os.path.dirname(folder)
        mine = lambda a: a["name"].lower().startswith(m["id"].lower())
        own = rel
        if several:
            own = plugin_release(releases, m["id"]) or rel
        own_zips = zip_assets(own)
        zip_ = (named_zip(own_zips, m["id"], own and own.get("tag_name"))
                or (next((a for a in own_zips if mine(a)), None) if several else (own_zips[0] if own_zips else None)))
        # A plugin in a folder of a bigger project (EasyPDM): the repository's topics and downloads
        # are the project's, not the plugin's.
        part = (not several and folder and not zip_ and not any("solidcraft" in t for t in r.get("topics", [])))
        name, desc, note = english(m, r)
        if part:
            note = NOTES.get(m["id"]) or f"Part of the bigger {r['name']} project: see its README for what else it needs."
        elif m["id"] in NOTES:
            note = " ".join(x for x in (NOTES[m["id"]], note) if x)
        out.append({
            "repo": r["full_name"],
            "url": f"{r['html_url']}/tree/{branch}/{urllib.parse.quote(folder)}" if (several or part) and folder else r["html_url"],
            "owner": r["owner"]["login"],
            "avatar": r["owner"]["avatar_url"],
            "id": m.get("id"),
            "name": name,
            "description": desc,
            "note": note,
            "version": m.get("version"),
            "entries": entries(m),
            "commands": len(m.get("runtime", {}).get("commands", [])),
            "permissions": permissions(m),
            "topics": [] if part else tags(r.get("topics", [])),
            "stars": r.get("stargazers_count", 0),
            "issues": r.get("has_issues", True),
            "license": (r.get("license") or {}).get("spdx_id"),
            "updated": r.get("pushed_at"),
            "created": r.get("created_at"),
            "release": own and {
                "tag": own["tag_name"],
                "url": own["html_url"],
                "date": own.get("published_at"),
                "zip": zip_["browser_download_url"] if zip_ else None,
                "notes": (own.get("body") or "").strip()[:NOTES_MAX],
            },
            "downloads": 0 if part else sum(a.get("download_count", 0) for a in assets if not several or mine(a)),
            "image": readme_image(r["full_name"], branch, folder if several or part else ""),
            "has_topic": "solidcraft-plugin" in r.get("topics", []),
            "icon_svg": icon(r["full_name"], branch, os.path.dirname(path), m),
        })
        if not isinstance(m.get("runtime"), dict):
            out[-1]["looks"] = True  # a theme or shader plugin: it changes how SolidCraft looks
        if r["full_name"].lower() in EXAMPLE_REPOS:
            # the date of the example's own last change, not of the whole app
            last = get(f"/repos/{r['full_name']}/commits?path={urllib.parse.quote(folder)}&per_page=1") or []
            out[-1].update(description=example_description(m), note=EXAMPLE_NOTE, stars=0, downloads=0,
                           topics=[], release=None, image=None, example=GUIDE, category="Examples",
                           updated=last[0]["commit"]["committer"]["date"] if last else r.get("pushed_at"))
            continue
        out[-1]["category"] = category(out[-1])
    return out


def collect(repos, old):
    """Every repository's cards. One with a manifest this script can't read keeps the cards it had
    (`old`), with a warning on the run, so it doesn't stop the rest. A network error does stop it."""
    out = []
    for repo in repos:
        print(repo, file=sys.stderr)
        try:
            out += plugins(repo)
        except (AttributeError, KeyError, TypeError, IndexError) as e:
            kept = [p for p in old if p["repo"].lower() == repo.lower()]
            print(f"::warning::{repo}: could not be read ({type(e).__name__}: {e}), kept its {len(kept)} old card(s)")
            out += kept
    return out


def main():
    with open(os.path.join(ROOT, "data", "plugins.json")) as f:
        old = json.load(f)["plugins"]
    out = collect(listed(), old)
    pages = workshop()
    for p in out:
        # a repository with one plugin is matched on the repository alone: its Workshop id may differ
        repo = p["repo"].lower()
        same_repo = [u for (r, _), u in pages.items() if r == repo]
        alone = sum(q["repo"].lower() == repo for q in out) == 1
        page = pages.get((repo, (p.get("id") or "").lower())) or (same_repo[0] if alone and len(same_repo) == 1 else None)
        if page:
            p["workshop"] = page
    # plugins without a zip to download last, as on the page
    out.sort(key=lambda p: (not (p.get("release") or {}).get("zip"), -p["stars"], p["name"].lower()))
    build_site.build(out)  # gives each plugin its slug, and writes the pages and sitemap
    data = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "plugins": out}
    with open(os.path.join(ROOT, "data", "plugins.json"), "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{len(out)} plugins", file=sys.stderr)


if __name__ == "__main__":
    main()
