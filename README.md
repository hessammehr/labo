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

Molsketch is a Git submodule. `make build-frontend` runs `make install` to initialise it, build the editor and install frontend dependencies.

## Serving over HTTPS using Tailscale
For actual deployment, using Tailscale serve is recommended. With Tailscale installed

```sh
make serve
```

Use `make serve LABO_BACKEND_PORT=8100 TAILSCALE_HTTPS_PORT=8443` to run alongside an existing local server or Tailnet proxy.

## Development

Run `make install` once, then `make dev`. To use a separate Molsketch checkout with a built React package, run `make dev MOLSKETCH_DIR=../molsketch-cljs`.

Update Molsketch with Git.

```sh
git submodule update --init --remote molsketch-cljs
make build-frontend
git commit -m "Update Molsketch" -- molsketch-cljs
```

After pulling changes to Labo, use `git submodule update --init` to check out the recorded revision.
