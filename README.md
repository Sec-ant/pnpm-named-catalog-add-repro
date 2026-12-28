# Adding a named catalog reference leaves an invalid default catalog

On the first add of `bar@catalog:custom`, pnpm creates a default catalog that refers to another catalog. The command then rejects its own entry and leaves it in [pnpm-workspace.yaml](pnpm-workspace.yaml).

For now, [specify the save target](#workaround-on-pnpm-12). The [proposed fix](#proposed-fix) makes the original command work.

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

## Workaround on pnpm 12

In a clean checkout, name the same catalog as the save target. This command succeeded offline with both `prefer` and `strict` on 12.30.0, 12.30.1 and 12.31.0.

```sh
pnpm add -w bar@catalog:custom --save-catalog-name=custom --offline --ignore-scripts
```

If you already ran the failing command, remove the added recursive entry shown above before retrying. Keep the explicit `bar@catalog:custom` selector. With just `bar` and the same save flag, `prefer` saved `workspace:^` and `strict` failed in this fixture.

## Proposed fix

**Use the explicit catalog reference before selecting an automatic save target.**

[The catalog decision](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/package-manager/src/catalog_mode.rs#L128-L190) currently chooses a destination from the previous specifier or configured save target, then recognizes only the exact reference to that destination. On a first add the destination is the default catalog, so the named reference can become its value.

The patch checks the requested specifier with pnpm's existing catalog parser and returns it without scheduling a catalog write. Normal catalog resolution still validates the reference. This gives the explicit selector precedence if a separate save target disagrees. It leaves ordinary version requests on the existing path.

With the patch, the original command saved `catalog:custom` and left the YAML unchanged in all three modes. A missing catalog still failed with `ERR_PNPM_CATALOG_ENTRY_NOT_FOUND_FOR_SPEC`. A pre-existing recursive entry still failed validation. In both failure cases the manifest and workspace file were untouched.

<details>
<summary>View the candidate patch for pnpm</summary>

This is a candidate source change for [pnpm/pnpm at `b5cc546161`](https://github.com/pnpm/pnpm/commit/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8). To inspect it in that checkout, save the diff with a final newline as `07-catalog-write.patch` and run `git apply --check 07-catalog-write.patch`.

```diff
diff --git a/pnpm/crates/package-manager/src/catalog_mode.rs b/pnpm/crates/package-manager/src/catalog_mode.rs
index 40e6ebbd5b..5cb6c06730 100644
--- a/pnpm/crates/package-manager/src/catalog_mode.rs
+++ b/pnpm/crates/package-manager/src/catalog_mode.rs
@@ -141,15 +141,8 @@ pub(crate) fn decide_catalog_outcome(
     }

-    let catalog_name = per_dep_catalog_name(dep.prev_specifier, save_catalog_name);
-    let catalog_specifier = if catalog_name == DEFAULT_CATALOG_NAME {
-        "catalog:".to_string()
-    } else {
-        format!("catalog:{catalog_name}")
-    };
-
-    if dep.bare_specifier == catalog_specifier {
+    if parse_catalog_protocol(dep.bare_specifier).is_some() {
         return Ok(CatalogDecisionOutcome {
             decision: CatalogDecision::Catalog {
-                manifest_specifier: catalog_specifier,
+                manifest_specifier: dep.bare_specifier.to_string(),
                 updated_entry: None,
             },
@@ -158,4 +151,10 @@ pub(crate) fn decide_catalog_outcome(
     }

+    let catalog_name = per_dep_catalog_name(dep.prev_specifier, save_catalog_name);
+    let catalog_specifier = if catalog_name == DEFAULT_CATALOG_NAME {
+        "catalog:".to_string()
+    } else {
+        format!("catalog:{catalog_name}")
+    };
     decide_catalog_entry(catalog_mode, catalogs, dep, prefix, catalog_name, catalog_specifier)
 }
```

</details>
