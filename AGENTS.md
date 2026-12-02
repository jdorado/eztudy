# [REPO CODE] EzStudy

A small, easy-to-edit learning app, built in public. `app/` is the product.

## Ownership

- `web/` is the removable frontend for chat, publishing, and following content.
- `api/` owns verified identity, tenant isolation, canonical learner/content data,
  and deterministic operations. Identity is only ever the verified one, never
  browser-supplied; canonical learner state is not kept in the browser.
- Ez owns reasoning, sessions, context, execution, and transport. Every tenant
  gets its own Ez deployment, workspace, and Markdown context.
- The installed `plugin/` CLI is the agent's only EzStudy read/write path.
  Agent-authored Markdown stays in the agent workspace until published through
  the plugin.

Read `docs/ez-eztudy-architecture-contract.md` before changing these boundaries.
Keep credentials, learner data, sessions, and local deployment state out of git.

## Local loop

Work directly on `main`; commit and push. Run `pnpm dev` from this directory for
local API and web hot reload (see `README.md` for one-time setup).
