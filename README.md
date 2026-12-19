<p align="center">
  <img src="frontend/public/logo.svg" alt="Labo" width="300" />
</p>

Labo's emphasis is on enabling continuous data acquisition in the lab, seamless access to data in notebooks like Jupyter and Marimo, and trivial setup with minimal dependencies.

## How to run Labo
Install uv, Bun, Git, Node.js with npm, and a JDK (21 recommended). DOCX and PDF export uses pandoc.

```sh
make build-frontend
make run
```

`make install` fetches the exact Molsketch commit in `molsketch.version`, builds its React package and installs the locked frontend dependencies. Both `make build-frontend` and `make dev` do this automatically. Subsequent runs reuse the compiled package in `frontend/.molsketch/`.

## Serving over HTTPS using Tailscale
For actual deployment, using Tailscale serve is recommended. With Tailscale installed

```sh
make serve
```

Use `make serve LABO_BACKEND_PORT=8100 TAILSCALE_HTTPS_PORT=8443` to run alongside an existing local server or Tailnet proxy.

## Development with hot code reloading on frontend and backend
```sh
make dev
```

### Working on Molsketch

To try local changes, build the React package in the editor checkout and point the development server at it. Rebuild the package after editing Molsketch. Production builds always use the pin.

```sh
(cd ../molsketch-cljs && npm ci && npm run build:react)
make dev MOLSKETCH_DIR=../molsketch-cljs
```

To update Labo to the latest Molsketch master, install the test browser once, then run the update.

```sh
(cd backend && uv run --extra e2e playwright install chromium --only-shell)
make update-molsketch
```

The update builds and tests the candidate against Labo's tracked files in a temporary checkout with disposable notebooks. Only after those checks pass does it change `molsketch.version` and rebuild locally. Review and commit the pin. No database conversion is needed. Historical KET drawings and editable SVG previews open directly in Molsketch.
