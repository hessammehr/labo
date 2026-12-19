<p align="center">
  <img src="frontend/public/logo.svg" alt="Labo" width="300" />
</p>

Labo's emphasis is on enabling continuous data acquisition in the lab, seamless access to data in notebooks like Jupyter and Marimo, and trivial setup with minimal dependencies.

## How to run Labo
Labo uses uv and Bun. Build the Molsketch React package in a sibling `molsketch-cljs` checkout before installing the frontend. DOCX and PDF export uses pandoc.

```sh
(cd ../molsketch-cljs && npm ci && npm run build:react)
```

```sh
make install
make build-frontend
make run
```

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
