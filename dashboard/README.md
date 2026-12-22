# CIDRA dashboard

Edit React components and their Vitest tests in `src/`. Put public assets in `public/` and Playwright scenarios in `e2e/`.

Install CIDRA with `pip install -e ".[dev]"` from the repository root. Start `cidra dashboard` for the API on port 8000. In another terminal, run these commands from `dashboard/`.

```sh
npm ci
npm run dev
```

Vite proxies `/api` and `/telemetry.json` to the Python server. Before submitting a UI change, stop Vite and run the checks in the same directory.

```sh
npm run lint
npm test
npm run build
npx playwright install chromium
npm run e2e
```

The build mirrors `dist/` into [cidra/static/](../cidra/static/) for the installed CLI. Review and commit the generated bundle with its source changes. Playwright starts its own servers on ports 8791 and 8792 using scratch data.
