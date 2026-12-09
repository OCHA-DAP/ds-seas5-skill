# Pages site

**Live:** https://ocha-dap.github.io/ds-seas5-skill/

The landing page plus per-product pages, using the template from
`OCHA-DAP/ds-geospatial-impact-estimates` (HDX v2 tokens, particle hero, cards). There is no
build step: `.github/workflows/deploy-pages.yml` assembles the site on push to `main` as

| Site path | Source |
|---|---|
| `/` | `pages/` as-is (landing, assets, product pages) |
| `/app/` | `docs/` — the SEAS5 alerts app, copied unchanged at deploy time |

so the app stays exactly where it always lived in the repo (`docs/`) and nothing about it
changes except the URL prefix. The site root, which used to serve the app directly, now serves
the landing page.

**Where the data comes from.** The app's generated data (`docs/data/`, `docs/raster/data/`,
`docs/cma/data/`) is not in git: the Databricks job "SEAS5 Skill Monthly Refresh"
(`databricks.yml`) computes it every issuance and uploads it as a bundle to the dev blob, and the
deploy downloads that bundle (`pipeline/sync_site_data.py`) — the same modality as the ENSO
slides. The runner never touches the database.

**Deploy triggers.** Push to `main` touching `pages/**` or `docs/**`; `workflow_dispatch`, which
the Databricks job fires when its bundle is up (and which takes an optional bundle `tag` to
republish an older issuance); and a cron at 06:00 UTC on the 7th as a fallback for that dispatch.

## Adding a page

Create a directory under `pages/` with an `index.html`, then add a card to `pages/index.html` —
copy an existing `<a class="k">` block and change the href, title, blurb and foot. Nothing on
this site is auth-gated; keep it that way or gate deliberately (see the geospatial repo's
README for the encrypted-page pattern).

## The HDX-signal hand-over — `/hdx-signal/`

`pages/hdx-signal/index.html` is the hand-written Pages rendering of
`docs/dev-notes/hdx-signal-data.md` (the in-repo, markdown source of the same text). It sits under
the landing page's **In development** section — work not yet a product. When the data or the
signal definition changes, edit both; the counts in the tables come from the
`build_hdx_signal_inputs.py` run logs.

## The Uganda analysis

`pages/uganda/index.html` is the **rendered** output of `analysis/uganda_hnrp.qmd`
(self-contained Quarto HTML). Editing the `.qmd` does not update the site — re-render and copy:

```bash
QUARTO_PYTHON=.venv/bin/python quarto render analysis/uganda_hnrp.qmd --to html
cp analysis/uganda_hnrp.html pages/uganda/index.html
```

## The Uganda flood-trigger plan

`pages/uganda-flood-trigger/index.html` is hand-authored HTML (no build step): the
OND 2026 flood-trigger design plan and options, synthesized from five country
documents shared Aug 2026 (DTM affected-by-district xlsx, UHF emerging-risk note,
El Niño impact retrospective, URCS/FAO flood-risk maps, FAO EWS/AA assessment) plus
the `/uganda/` analysis's FloodScan/SEAS5 layers. The source documents are not
committed or republished — the page quotes district-level facts only. Edit the HTML
directly to update.

## The ENSO slides (every country)

`pages/enso/` is a country-selector page (dropdown with English/French country names;
selection and language land in `?country=ISO3&lang=fr`) over per-country slide pairs —
inline SVGs with selectable text plus vector PDFs, EN + FR. **The slides are not in
git** and not in the Pages artifact: ~730 MB of `{ISO3}_slide{1,2}[_fr].svg` +
`{ISO3}[_fr].pdf` live on the dev `projects` blob under
`ds-seas5-skill/processed/enso_slides/`, one folder per upload (`<version>/`, the upload
time in UTC), with `current.json` naming the live version and listing the countries and
issuance. The page asks the team's token issuer (`chd-ds-token-issuer`,
`?app=seas5-skill&tier=enso-slides`) for a read-only SAS for that folder alone, valid 24 h,
keeps it in `localStorage` (at most 23 h), and loads `current.json` and each slide straight
from blob. SVGs and `current.json` are stored gzip-compressed. Files in a version folder
carry a year's cache header, but the token is part of each address, so a browser reuses a
file only while it keeps the same token; `current.json` is checked on every visit. On a local server
(`localhost`, `127.0.0.1`, `0.0.0.0`) the page reads a local render (`pages/enso/slides/`
and `pages/enso/countries.json`) instead, so new slides can be checked before upload; add
`?blob=1` to read blob from there. French country names:
`analysis/country_names_fr.json` (NE `NAME_FR` + UN short names).

To refresh after a new SEAS5 issuance (needs a current `skill_stats_grid_detrended.nc`;
the script asserts its vintage — the slide-1 correlations are cached in
`analysis/_png_enso_cache/corr_*.npz` so this is render-only, ~30 min):

```bash
rm -f /tmp/skill_stats_grid_detrended.nc
uv run python analysis/png_enso_slides.py --country all --force
uv run python pipeline/sync_enso_slides.py upload     # needs the write SAS
```

No deploy is needed: the page reads the slides from blob. `upload` first checks that every
listed country has all six files and that the set has at least 90% of the live countries
(`--allow-shrink` when the list really shrank). It then writes a new version folder and
only then `current.json`, so pages opened after the upload ends show the new set, and a
failed upload never shows (run it again). Old version folders stay
on blob; delete them by hand now and then. `download` fetches the live version for local
work. On the first deploy of this setup (while the live `/enso/` still carries its own
slides) any problem with the issuer or blob stops the deploy, so the old page stays. Once
the live page reads blob, problems only warn (see `deploy-pages.yml`).

Add `--recompute` only if the ERA5 record itself moved (new year of data).
`pages/{png,tls,ner}-enso/` are redirect stubs kept so shared links survive.

## Hidden, password-protected stories

`pages/chad-2026/index.html` ("Three Alarms Over Chad", the public-audience story of the 2026
Chad drought anticipatory action) is **unlisted** (no card on the landing page, `noindex`) and
**password-gated**: the whole story document is AES-256-GCM encrypted (PBKDF2-SHA256 key, same
construction as the CMA mirror) and embedded in a small shell that decrypts in-browser. Like the
CMA gate this is a share-by-link courtesy gate, not hard security — the repo is public.

The **plaintext source is not in git** (`analysis/_stories/` is gitignored — a committed copy
would defeat the gate). The durable copy lives on the dev `projects` blob at
`ds-seas5-skill/processed/stories/chad_2026.html`. The password is not in the repo either (ask
the CHD data science team). To edit the story:

```bash
uv run python -c "import ocha_stratus as s; open('analysis/_stories/chad_2026.html','wb').write(
  s.load_blob_data('ds-seas5-skill/processed/stories/chad_2026.html', stage='dev', container_name='projects'))"
# edit analysis/_stories/chad_2026.html, then re-encrypt and re-upload the source:
PAGE_PASSWORD=... uv run python pipeline/encrypt_page.py analysis/_stories/chad_2026.html \
    pages/chad-2026/index.html --title "Three Alarms Over Chad"
uv run python -c "import ocha_stratus as s; s.upload_blob_data(open('analysis/_stories/chad_2026.html','rb').read(),
  'ds-seas5-skill/processed/stories/chad_2026.html', stage='dev', container_name='projects')"
```

Changing the password = re-running `encrypt_page.py` with the new one. Any other self-contained
HTML document can be gated the same way (`pipeline/encrypt_page.py --help`).

## Checking locally

```bash
mkdir -p /tmp/seas5-site && rsync -a --delete pages/ /tmp/seas5-site/ && rsync -a docs/ /tmp/seas5-site/app/
python3 -m http.server -d /tmp/seas5-site 8000
```
