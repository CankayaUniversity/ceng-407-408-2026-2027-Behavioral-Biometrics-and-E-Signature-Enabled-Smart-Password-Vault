# Desktop UI workspace

npm workspace for the Heisenberg Vault desktop app. Setup and behavior are
described in the [desktop guide](../../README.md) and the
[main README](../../../../README.md).

| Path | Contents |
|---|---|
| `electron/` | Electron main process, preload and bridges to the Python workers |
| `apps/web/` | React screens, built with Vite |
| `packages/ui/` | Shared shadcn/ui components and theme |
| `tests/` | Node tests and smoke tests |

```bash
npm ci
npm run build --workspace=web
npm run desktop:start
npm run lint && npm run typecheck
```

The test scripts are listed in `package.json`.

## Adding a UI component

From this directory:

```bash
npx shadcn@latest add button -c apps/web
```

Components are placed in `packages/ui/src/components` and imported as
`@workspace/ui/components/button`.
