# The reader pilot

App docs move from Sphinx to Malachite hubs read in Malachite reader (the owner's decision, 2026-12-09). This folder
is the first one, for review: **Julix's next docs** (its `main`, the docs `/docs/julix/next/` shows) converted to a hub
and exported by released Malachite 0.4.0. Nothing in the site's navigation links to it, and the Sphinx docs at
`/docs/julix/` stay as they are.

| Path | What |
| --- | --- |
| `/docs/julix/reader/` | `julix/export/`: the hub exported as a site (`paperboat hub site`), committed as exported: CI has no Malachite |
| `/julix/docs-reader/` | `julix/docs-reader.html`: the same export in the site's chrome, through Malachite's `<malachite-reader>` element |

`build.py` (`reader_pilot`) copies both into the site when it builds that app. The link check treats a link from the
export into another section's docs (a `:pb:` link in the rst) as it treats a `:pb:` link: a page still to be written
only warns.

## Remaking the export

The hub itself isn't kept: `docs/site/rst2hub.py` writes it from the app's Sphinx docs, and the export is made from
it. Fix the converter, never the export by hand.

```sh
git -C ../julix archive origin/main docs | tar -x -C /tmp/julix          # Julix's docs, as of main
python3 docs/site/rst2hub.py /tmp/julix/docs /tmp/julix-docs-hub --app julix --title "Julix docs" \
  --icon pages/julix/tile.png --unreleased https://paperboatlab.org/apps/julix/ \
  --banner-title "Pilot · unreleased docs (Julix next)"
export PAPERBOAT_HOME=/tmp/pb-scratch                                    # never your own
paperboat hub add /tmp/julix-docs-hub
paperboat hub site "Julix docs" /tmp/julix-site                          # Malachite 0.4.0
rm -rf reader-pilot/julix/export && cp -a /tmp/julix-site reader-pilot/julix/export
```

The committed export is from Julix `main` at 6e1c83b, by Malachite 0.4.0.
