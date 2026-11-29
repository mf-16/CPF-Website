# Common Provenance Model website

The sources of the Common Provenance Model website, and `build.py`, which builds them
into the published site.

```mermaid
flowchart LR
  edit["Edit the sources"] --> local["Build and preview<br>locally"]
  local --> pr["Open a<br>pull request"]
  pr --> check{"GitHub Actions<br>builds it"}
  check -- "❌" --> edit
  check -- "✅" --> merge["Merge to main"]
  merge --> live(["Published on<br>GitHub Pages"])
```

## How it works

```mermaid
flowchart LR
  subgraph sources["Sources: edit these"]
    site["site/<br>pages, CSS, images"]
    partials["partials/<br>header, footer"]
    ttl["ontologies/#lt;name#gt;/<br>#lt;name#gt;.ttl"]
    extra["ontologies/#lt;name#gt;/<br>sections/, img/"]
  end
  subgraph build["build.py"]
    copy["copy, fill in<br>header and footer"]
    widoco["Widoco"]
    fit["fit into the site"]
  end
  subgraph generated["Generated: never edit"]
    out["_site/"]
    ghp["gh-pages branch"]
  end
  site --> copy
  partials --> copy
  partials --> fit
  ttl --> widoco --> fit
  extra --> fit
  copy --> out
  fit --> out
  out -- "push to main" --> ghp --> pages(["GitHub Pages"])
```

- Edit only the sources. Every build replaces `_site/` and `gh-pages` completely.
- A local build gives exactly the files GitHub Actions publishes.
- Ontologies: CPM-O, PBM-O and PDG-O, published at `/ns/cpm/`, `/ns/pbm/` and `/ns/pdg/`.

## Running the build

### Building the site locally

#### Requirements

- Python 3.9+
- Java 17+
- Internet: the first build downloads Widoco (38 MB), and every build fetches PROV-O
  from w3.org.

#### Build and preview

```bash
python3 build.py                       # Windows: py build.py
python3 -m http.server 8000 -d _site   # then open http://localhost:8000/
```

#### Command-line options

| Option | Effect |
|---|---|
| `--out DIR` | Build into `DIR`, which must be new, empty or an earlier build. |
| `--widoco JAR` | Use this Widoco jar, without the checksum check. |
| `--base-path /X` | Prefix the root-relative links (`/about/`, `/assets/site.css`) with `/X`, for a site served from the subfolder `/X/`. |

### Publishing with GitHub Actions

`.github/workflows/build.yml` runs `build.py`. Without a custom domain, GitHub Pages
serves the site from `https://<owner>.github.io/<repository>/`, so the workflow builds
with `--base-path /<repository>`. With a custom domain, add a file `site/CNAME` that
contains only the domain (e.g. `www.commonprovenancemodel.org`); the workflow then
builds without a base path and the file is published, which keeps the domain set.

| Event | Build | Publish |
|---|:---:|:---:|
| Pull request | ✅ | |
| Push to `main`, including merges and web edits | ✅ | ✅ |

- **Publish**: replaces the contents of the `gh-pages` branch with `_site/` and commits
  them as `Deploy <commit>: <subject>`. GitHub Pages serves it about a minute later.
- **Failed run**: nothing is published. The **Build the site** step of the run shows
  the error. If the cause was temporary, click **Re-run jobs**.

## What the build does

1. Checks the output folder and Java.
2. Gets Widoco 1.4.25 into `.cache/` and checks its SHA-256.
3. Copies `site/`, replacing the `<!-- include: header -->` and
   `<!-- include: footer -->` lines with the files in `partials/`.
4. For each `ontologies/<name>/`:
   1. Widoco turns `<name>.ttl` into `ns/<name>/`: the page plus `.ttl`, `.owl`, `.nt`
      and `.jsonld` downloads.
   2. Checks that PROV-O was imported. Offline, Widoco quietly leaves it out.
   3. Copies `sections/` over Widoco's sections, and copies `img/`.
   4. Adds the site header, footer and CSS, and removes the draft banner and
      provenance link.
5. Swaps the result into `_site/`.

Any problem stops the build with a block saying where, what, why and how to fix it.
`_site/` is left as it was.
