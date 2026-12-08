# Forecast Anything site

The public site is a separate Vite project. React renders its TSX components to static HTML at build time, so the page needs no API, model weights or console. Without JavaScript the whole page is readable, including the engraved plate, the results table and the commands. A small script adds the engraving animation, the draggable cutoff, section reveals and copy buttons, and respects `prefers-reduced-motion`.

From the repository root, with Node 24.5 or later:

```sh
npm --prefix site ci
npm --prefix site run build
npm --prefix site run preview -- --host 127.0.0.1 --port 4176
```

Open [the local preview](http://127.0.0.1:4176/). The generated site is in `site/dist/`; serve that directory with any static HTTP server. For development, use `npm --prefix site run dev`.

## Beat the model

`play/index.html` is a second static page: the visitor draws the days after a cutoff, then sees what happened and what Timestral 28M forecast. `scripts/build_play_data.py` (repository root) writes `src/play-data.json` from public Wikimedia and npm series; it needs the network and the local weights. Cutoffs follow the rule in that script, fixed before looking at scores. `scripts/play-og.mjs` draws the page's share image into `public/play-og.png`.

## Content sources

- `src/plate.ts` draws the hero plate. Its series is synthetic and seeded, and labelled on the page as illustrative.
- `src/vitePlate.ts` draws Fig. 3 from `src/plate-data.json`: daily npm downloads of vite and, for every cutoff, the quantiles Timestral 28M forecast from the days published by then. `scripts/build_site_plate.py` regenerates the file from a raw series captured by the public demo protocol; it needs the local weights. The figure opens on the latest cutoff and always shows the in-band total across all cutoffs.
- Both run the same code at build time and in the browser.
- `src/results.ts` holds the V1 holdout numbers. They are copied from [`benchmarks/v1-holdout-results.md`](../benchmarks/v1-holdout-results.md); update both together.
- Motion uses [Motion](https://motion.dev/). The fonts (Anton, Libre Caslon Text, JetBrains Mono) are bundled locally under the [SIL Open Font License](src/fonts/OFL.txt).

## Checks

With the preview running, use the console's existing Playwright installation:

```sh
node site/scripts/check.mjs apps/console/node_modules/playwright/index.mjs /tmp/forecast-site-screens
```

The script checks:

- five viewports, with no horizontal scroll;
- the plate and the table values;
- the primary action inside the first viewport;
- the cutoff control from the keyboard;
- the static files the page links to;
- the page with JavaScript disabled.

Pass a local path to `axe.min.js` as the third argument to also check accessibility rules. Set `SITE_URL` to test another preview address.
