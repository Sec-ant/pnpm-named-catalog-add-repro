# Adding a named catalog reference leaves an invalid default catalog

On the first add of `bar@catalog:custom`, pnpm creates a default catalog that refers to another catalog. The command then rejects its own entry and leaves it in [pnpm-workspace.yaml](pnpm-workspace.yaml).

## Reproduce

Use pnpm 12.31.0. The [root project](package.json) starts with no dependencies. A [local workspace package](bar/package.json) provides `bar@1.0.0`, so the command can resolve it offline.

```sh
git clone https://github.com/Sec-ant/pnpm-named-catalog-add-repro.git
cd pnpm-named-catalog-add-repro
pnpm add -w bar@catalog:custom --offline --ignore-scripts
git diff -- package.json pnpm-workspace.yaml
```

The add exits with code 1 and `ERR_PNPM_CATALOG_ENTRY_INVALID_RECURSIVE_DEFINITION`. Run `git diff` even though the add failed.

```diff
 catalogs:
   custom:
     bar: 1.0.0
+catalog:
+  bar: catalog:custom
```

## Expected behavior

The named catalog already contains a valid version. pnpm should save `"bar": "catalog:custom"` in the root manifest and leave the workspace file alone. If pnpm rejects the request, it should leave valid configuration on disk.

## Compare catalog modes

Change `catalogMode` in a fresh copy for each run. Reusing the failed workspace would start the next test with the invalid entry already present.

| Mode | Exit code | Root package.json | Workspace YAML |
| --- | ---: | --- | --- |
| `prefer` | 1 | Unchanged | Adds the recursive entry |
| `strict` | 1 | Unchanged | Adds the recursive entry |
| `manual` | 0 | Adds `"bar": "catalog:custom"` | Unchanged |

The same results occur on 12.29.0, 12.30.0, 12.30.1 and 12.31.0.
