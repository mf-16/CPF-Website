#!/usr/bin/env python3
"""Build the Common Provenance Model website.

    python build.py                 build the site into _site/
    python build.py --out DIR       build into DIR instead
    python build.py --widoco JAR    use this Widoco jar instead of downloading one
    python build.py --base-path /X  for a site served from the subfolder /X/

On Windows, use `py` instead of `python`. Needs Python 3.9+, Java 17+ and
internet access. README.md explains what the build does and how to change it.
"""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"              # pages, CSS, fonts, images: copied as they are
PARTIALS = ROOT / "partials"      # header.html and footer.html
ONTOLOGIES = ROOT / "ontologies"  # one folder per ontology, published under /ns/<name>/
CACHE = ROOT / ".cache"           # the downloaded Widoco jar
DEFAULT_OUT = ROOT / "_site"

# Links in Widoco's pages that point into this site are made root-relative.
SITE_URL = "https://www.commonprovenancemodel.org"

# The Widoco release the site is built with. To upgrade, see README.md,
# section "Upgrading Widoco".
WIDOCO_VERSION = "1.4.25"
WIDOCO_URL = (
    f"https://github.com/dgarijo/Widoco/releases/download/v{WIDOCO_VERSION}/"
    f"widoco-{WIDOCO_VERSION}-jar-with-dependencies_JDK-17.jar"
)
WIDOCO_SHA256 = "be57a270fffb91e55810fa308717e704a44e2e7c027a3d68125a49da6c8b4e2b"
WIDOCO_FLAGS = ["-getOntologyMetadata", "-rewriteAll", "-lang", "en"]
MIN_JAVA = 17

# Root-relative links (href="/...", src="/...", url(/...), meta refresh url=/...),
# rewritten by --base-path for a site served from a subfolder.
ROOT_LINK = re.compile(r'(\s(?:href|src|action)=["\'])/(?!/)')
REFRESH_LINK = re.compile(r'(<meta http-equiv="refresh" content="\d+;\s*url=)/(?!/)', re.I)
CSS_LINK = re.compile(r'(url\(\s*["\']?)/(?!/)')
BASE_PATH = re.compile(r"(/[A-Za-z0-9._~-]+)+")

# A line such as `<!-- include: header -->` is replaced by partials/header.html.
INCLUDE = re.compile(r"^<!-- include: ([\w-]+) -->\n", re.M)
# Anything that looks like an include line but is not written exactly as above.
LOOSE_INCLUDE = re.compile(r"<!--\s*include", re.I)


class BuildError(Exception):
    """A problem the build cannot work around. main() prints it and stops."""

    def __init__(self, where, problem, cause, fix, readme, details="", output_changed=False):
        super().__init__(problem)
        self.where = where
        self.problem = problem
        self.cause = cause
        self.fix = fix
        self.readme = readme
        self.details = details
        self.output_changed = output_changed

    def report(self):
        lines = [
            "",
            "build.py: the build stopped.",
            "",
            f"  Where:    {self.where}",
            f"  Problem:  {self.problem}",
            f"  Cause:    {self.cause}",
            f"  Fix:      {self.fix}",
            f"  Read:     README.md, section \"{self.readme}\"",
            "",
        ]
        return "\n".join(lines)


# --- small helpers -----------------------------------------------------------

def say(message):
    # flush, so progress lines and an error on stderr appear in the right order
    print(message, flush=True)


def read(path):
    # newline="" keeps line endings exactly as they are in the file.
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def shown(path):
    """A path as the user should see it: relative to the repo when inside it."""
    path = Path(path)
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --- step 1: check the tools -------------------------------------------------

def check_java():
    """Stop unless `java` is on the PATH and is version 17 or newer."""
    if shutil.which("java") is None:
        raise BuildError(
            where="your system",
            problem="the `java` command was not found.",
            cause="Java is not installed, or it is not on your PATH.",
            fix=f"Install Java {MIN_JAVA} or newer (for example Eclipse Temurin from "
                "https://adoptium.net), open a new terminal and run the build again.",
            readme="Requirements")
    run = subprocess.run(["java", "-version"], capture_output=True,
                         encoding="utf-8", errors="replace")
    # `java -version` prints e.g. `openjdk version "17.0.9"` or `java version "1.8.0_391"`.
    match = re.search(r'version "(\d+)(?:\.(\d+))?', run.stderr + run.stdout)
    if not match:
        return  # Unknown format: let Widoco try, it reports its own errors.
    major = int(match.group(1))
    if major == 1:
        major = int(match.group(2) or 0)
    if major < MIN_JAVA:
        raise BuildError(
            where="your system",
            problem=f"`java` is version {major}; Widoco {WIDOCO_VERSION} needs {MIN_JAVA} or newer.",
            cause="An older Java is installed, or comes first on your PATH.",
            fix=f"Install Java {MIN_JAVA} or newer and make sure `java -version` shows it.",
            readme="Requirements")


def widoco_jar(given):
    """Return the Widoco jar to use: the one given, or the pinned release."""
    if given:
        jar = Path(given).resolve()
        if not jar.is_file():
            raise BuildError(
                where=f"--widoco {given}",
                problem="that file does not exist.",
                cause="The path passed to --widoco is wrong.",
                fix="Pass the path of a Widoco jar, or leave --widoco out to use the pinned release.",
                readme="Command-line options")
        say(f"Using Widoco jar {shown(jar)} (not checked against the pinned checksum)")
        return jar

    jar = CACHE / f"widoco-{WIDOCO_VERSION}.jar"
    if jar.is_file() and sha256(jar) == WIDOCO_SHA256:
        return jar

    say(f"Downloading Widoco {WIDOCO_VERSION} (38 MB) into {shown(CACHE)}/ ...")
    CACHE.mkdir(exist_ok=True)
    part = jar.with_name(jar.name + ".part")
    try:
        with urllib.request.urlopen(WIDOCO_URL, timeout=60) as response, open(part, "wb") as out:
            shutil.copyfileobj(response, out)
    except (urllib.error.URLError, OSError) as error:
        part.unlink(missing_ok=True)
        raise BuildError(
            where=WIDOCO_URL,
            problem=f"downloading Widoco failed: {error}",
            cause="No internet access, GitHub is unreachable, or a proxy or firewall blocks it. "
                  "On macOS, Python may be missing its certificates (CERTIFICATE_VERIFY_FAILED).",
            fix="Check your connection and run the build again, or download the jar yourself "
                "and pass it with --widoco.",
            readme="Troubleshooting")
    digest = sha256(part)
    if digest != WIDOCO_SHA256:
        part.unlink()
        raise BuildError(
            where=WIDOCO_URL,
            problem=f"the downloaded jar has SHA-256 {digest}, expected {WIDOCO_SHA256}.",
            cause="The download was corrupted or replaced on the way.",
            fix="Run the build again. If it keeps happening, do not use the file; ask a maintainer.",
            readme="Troubleshooting")
    part.replace(jar)
    return jar


# --- step 2: the site pages --------------------------------------------------

def partial(name, page):
    path = PARTIALS / f"{name}.html"
    if not path.is_file():
        raise BuildError(
            where=page,
            problem=f"the page includes `{name}`, but {shown(path)} does not exist.",
            cause="A typo in the include line, or the partial was renamed or deleted.",
            fix="Use <!-- include: header --> or <!-- include: footer -->, "
                "or add the missing file to partials/.",
            readme="Change the header or footer")
    return read(path)


def fill_includes(text, page):
    """Replace each `<!-- include: NAME -->` line with partials/NAME.html."""
    text = INCLUDE.sub(lambda m: partial(m.group(1), page), text)
    if LOOSE_INCLUDE.search(text):
        raise BuildError(
            where=page,
            problem="an include line is not written the way the build expects.",
            cause="Extra spaces, a missing `-->`, or other text on the same line.",
            fix="Put exactly <!-- include: header --> (or footer) on a line of its own.",
            readme="Change the header or footer")
    return text


def copy_site(out):
    shutil.copytree(SITE, out)
    for page in sorted(out.rglob("*.html")):
        source = f"site/{page.relative_to(out).as_posix()}"
        write(page, fill_includes(read(page), source))


# --- step 3: the ontology pages ----------------------------------------------

def replace_once(text, old, new, what, page):
    """Replace `old` with `new`, insisting that `old` occurs exactly once."""
    count = text.count(old)
    if count != 1:
        raise widoco_changed(page, what, count)
    return text.replace(old, new)


def widoco_changed(page, what, count):
    return BuildError(
        where=f"{page} (written by Widoco)",
        problem=f"expected exactly 1 {what}, found {count}.",
        cause="Widoco's output has changed, most likely because a different Widoco "
              "version is in use.",
        fix="Update the matching edit in fit_widoco_page() in build.py to the new output.",
        readme="Upgrading Widoco")


def fit_widoco_page(text, page):
    """Turn Widoco's index-en.html into a page of this site."""
    # Links into this site become root-relative, so they work on any host.
    text = text.replace(f'href="{SITE_URL}/', 'href="/')
    text = replace_once(
        text, "<head>\n",
        '<head>\n<meta name="viewport" content="width=device-width, initial-scale=1">\n',
        "<head> line", page)
    text = replace_once(
        text, "  </head> \n",
        '  <link rel="stylesheet" href="/assets/widoco-theme.css">\n</head> \n',
        "</head> line", page)
    # The provenance/ page is not published, so its link goes too.
    text = replace_once(
        text,
        '<a href="provenance/provenance-en.html" target="_blank">Provenance of this page</a><hr/>\n',
        "\n", '"Provenance of this page" link', page)
    # The "Ontology Specification Draft" banner is not shown on this site.
    text, count = re.subn(
        r'<div class="status">\n<div>\n<span>[^<]*</span>\n</div>\n</div>', "", text)
    if count != 1:
        raise widoco_changed(page, "status banner", count)
    text = replace_once(text, "<body>\n", "<body>\n" + partial("header", page) + "\n",
                        "<body> line", page)
    text = replace_once(text, "</body>", partial("footer", page) + "\n</body>",
                        "</body> tag", page)
    return text


def run_widoco(jar, ttl, dest):
    run = subprocess.run(
        ["java", "-jar", str(jar), "-ontFile", str(ttl), "-outFolder", str(dest), *WIDOCO_FLAGS],
        capture_output=True, encoding="utf-8", errors="replace")
    if run.returncode == 0 and (dest / "index-en.html").is_file():
        return
    log = run.stdout + run.stderr
    # Widoco tries every RDF parser in turn and logs them all; the Turtle
    # parser's message is the one that names the actual mistake.
    turtle = re.search(r"RDFParseException: (.+?\[line (\d+)\])", log)
    if turtle:
        raise BuildError(
            where=f"{shown(ttl)}, line {turtle.group(2)}",
            problem=f"not valid Turtle: {turtle.group(1)}",
            cause="A syntax error in the ontology file (the full Widoco log is printed above).",
            fix="Fix that line and run the build again.",
            readme="Edit an ontology",
            details=log)
    raise BuildError(
        where=shown(ttl),
        problem=f"Widoco failed (exit code {run.returncode}); its log is printed above.",
        cause="Usually a mistake in the .ttl file; the log says what Widoco could not read.",
        fix=f"Fix {shown(ttl)} and run the build again.",
        readme="Edit an ontology",
        details=log)


def build_ontology(name, out, jar):
    src = ONTOLOGIES / name
    dest = out / "ns" / name
    page = f"ns/{name}/index-en.html"
    ttl = src / f"{name}.ttl"
    if not ttl.is_file():
        raise BuildError(
            where=shown(src),
            problem=f"this ontology folder has no {name}.ttl.",
            cause="Every folder in ontologies/ is built as an ontology, and the "
                  "file must be named after the folder.",
            fix=f"Add or rename the ontology file to {shown(ttl)}, or remove the folder.",
            readme="Add an ontology")

    run_widoco(jar, ttl, dest)

    # Widoco does not fail when it cannot download an imported ontology
    # (PROV-O, from w3.org): it documents the ontology without it. Catch that.
    html = read(dest / "index-en.html")
    if "owl:imports" in read(ttl) and "<dt>Imported Ontologies:</dt>" not in html:
        raise BuildError(
            where=page,
            problem=f"{name}.ttl imports another ontology, but Widoco's page lists none.",
            cause="Widoco could not download the imported ontology (PROV-O from w3.org), "
                  "so the page would be incomplete.",
            fix="Check your internet connection and run the build again. "
                "In GitHub Actions, re-run the failed job.",
            readme="Troubleshooting")

    # Hand-written sections replace the ones Widoco generated.
    for section in sorted((src / "sections").glob("*.html")):
        target = dest / "sections" / section.name
        if not target.is_file():
            raise BuildError(
                where=shown(section),
                problem="Widoco generates no section with this name, so it would not appear "
                        "on the page.",
                cause="A typo in the file name. Sections are named like introduction-en.html.",
                fix=f"Rename it to one of: {', '.join(sorted(p.name for p in (dest / 'sections').iterdir()))}.",
                readme="Edit an ontology's hand-written sections")
        shutil.copyfile(section, target)
    if (src / "img").is_dir():
        shutil.copytree(src / "img", dest / "img")
    # Widoco's "provenance of this page" folder is not published.
    shutil.rmtree(dest / "provenance", ignore_errors=True)

    text = fit_widoco_page(html, page)
    write(dest / "index-en.html", text)
    write(dest / "index.html", text)  # so /ns/<name>/ serves the page


# --- step 4: a site served from a subfolder ----------------------------------

def apply_base_path(out, base):
    """Prefix the root-relative links with `base` (e.g. /CPF-Website).

    The pages link root-relatively (/about/, /assets/site.css), which works when
    the site is served from the root of a domain. GitHub Pages without a custom
    domain serves it from https://<owner>.github.io/<repository>/ instead.
    """
    for page in sorted(out.rglob("*.html")):
        text = read(page)
        text = ROOT_LINK.sub(lambda m: m.group(1) + base + "/", text)
        text = REFRESH_LINK.sub(lambda m: m.group(1) + base + "/", text)
        write(page, text)
    for css in sorted(out.rglob("*.css")):
        write(css, CSS_LINK.sub(lambda m: m.group(1) + base + "/", read(css)))


# --- putting it together -----------------------------------------------------

def check_out_folder(out):
    """Stop before wiping a folder that is not a build of this site."""
    sources = [ROOT / name for name in ("site", "partials", "ontologies", ".git", ".github", ".cache")]
    if out == ROOT or out in ROOT.parents or any(out == s or s in out.parents for s in sources):
        raise BuildError(
            where=f"--out {shown(out)}",
            problem="this folder is the repository, contains it, or holds its sources.",
            cause="The output folder is deleted and rebuilt on every run.",
            fix="Pass a new or empty folder, or leave --out out to build into _site/.",
            readme="Command-line options")
    looks_like_build = (out / "assets" / "site.css").is_file() and (out / "ns").is_dir()
    if out != DEFAULT_OUT and out.is_dir() and any(out.iterdir()) and not looks_like_build:
        raise BuildError(
            where=f"--out {shown(out)}",
            problem="this folder is not empty and is not an earlier build of the site.",
            cause="The output folder is deleted and rebuilt on every run.",
            fix="Pass a new or empty folder, or leave --out out to build into _site/.",
            readme="Command-line options")


def ontology_names():
    return sorted(p.name for p in ONTOLOGIES.iterdir()
                  if p.is_dir() and not p.name.startswith("."))


def build(out, jar, base=""):
    # Build into a temporary folder and swap it in at the end, so a failed
    # build leaves the previous output untouched.
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        say(f"Copying {shown(SITE)}/ and filling in the header and footer")
        copy_site(tmp)
        for name in ontology_names():
            say(f"Widoco {WIDOCO_VERSION}: {shown(ONTOLOGIES / name / (name + '.ttl'))} -> ns/{name}/")
            build_ontology(name, tmp, jar)
        if base:
            say(f"Prefixing root-relative links with {base}")
            apply_base_path(tmp, base)
        if out.exists():
            try:
                shutil.rmtree(out)
            except OSError as error:
                raise BuildError(
                    where=f"{shown(out)}/",
                    problem=f"the new build is ready, but the old one could not be deleted: {error}",
                    cause="A program has a file or folder in it open, for example an "
                          "Explorer window, an editor or a terminal.",
                    fix="Close it and run the build again.",
                    readme="Troubleshooting",
                    output_changed=True)
        tmp.replace(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Build the Common Provenance Model website.")
    parser.add_argument("--out", default=str(DEFAULT_OUT),
                        help="output folder (default: _site/); it is replaced on every run")
    parser.add_argument("--widoco", metavar="JAR",
                        help="use this Widoco jar instead of downloading the pinned release")
    parser.add_argument("--base-path", metavar="PATH", default="",
                        help="the subfolder the site is served from, e.g. /CPF-Website "
                             "(default: none, the site is served from the root of a domain)")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    base = args.base_path.rstrip("/")
    if base and not BASE_PATH.fullmatch(base):
        parser.error(f"--base-path must look like /folder or /folder/sub, not {args.base_path!r}")

    try:
        check_out_folder(out)
        check_java()
        jar = widoco_jar(args.widoco)
        build(out, jar, base)
    except BuildError as error:
        if error.details:
            print(error.details, file=sys.stderr)
        print(error.report(), file=sys.stderr)
        if error.output_changed:
            print(f"{shown(out)}/ may be incomplete; run the build again.", file=sys.stderr)
        else:
            print(f"{shown(out)}/ was not changed.", file=sys.stderr)
        sys.exit(1)

    files = sum(1 for p in out.rglob("*") if p.is_file())
    print(f"\nBuilt {files} files into {shown(out)}/")
    print(f"Preview: python -m http.server 8000 -d {shown(out)}   (Windows: py -m http.server ...)")
    print("then open http://localhost:8000/")


if __name__ == "__main__":
    main()
