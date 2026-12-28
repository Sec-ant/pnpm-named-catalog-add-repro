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

[pnpm/pnpm#19388](https://github.com/pnpm/pnpm/issues/19388) describes the invalid entry. [PR #19394](https://github.com/pnpm/pnpm/pull/19394) validates the request before pnpm writes catalog changes.

**Use the explicit catalog reference before selecting an automatic save target.**

[The catalog decision](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/package-manager/src/catalog_mode.rs#L128-L190) currently chooses a destination from the previous specifier or configured save target, then recognizes only the exact reference to that destination. On a first add the destination is the default catalog, so the named reference can become its value.

The add command checks explicit selectors with pnpm's catalog resolver before applying any project changes. On a first add, the requested catalog name takes precedence over the default save target. Comparing parsed names handles both spellings of the default catalog. When the old catalog no longer lists the dependency, pnpm can save the requested reference without writing it as a version into the old catalog.

With the patch, the original command saved `catalog:custom` and left the YAML unchanged in all three modes. A missing catalog still failed with `ERR_PNPM_CATALOG_ENTRY_NOT_FOUND_FOR_SPEC`. A pre-existing recursive entry still failed validation. In both failure cases the manifest and workspace file were untouched.

The regression tests also cover a command that updates one dependency and requests a missing catalog entry for another. With pruning enabled, the failed command leaves the old catalog ranges in place and a frozen install still succeeds.

The check only covers the reference itself. With `catalogPrune: true`, switching between two valid entries in `manual` or `prefer` can still remove the old entry if offline resolution fails with `ERR_PNPM_NO_OFFLINE_META`. I reproduced this on 12.31.0 and with the patch.

<details>
<summary>View the patch and regression tests</summary>

This diff matches [`42ab3db68e`](https://github.com/pnpm/pnpm/commit/42ab3db68e5a629dea1416110fb76062f650de78) against [`b5cc546161`](https://github.com/pnpm/pnpm/commit/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8). To check it against that base, save it as `07-catalog-write.patch` with a final newline and run `git apply --check 07-catalog-write.patch`.

```diff
diff --git a/.changeset/add-explicit-catalog-reference.md b/.changeset/add-explicit-catalog-reference.md
new file mode 100644
index 0000000000..b3673bcaec
--- /dev/null
+++ b/.changeset/add-explicit-catalog-reference.md
@@ -0,0 +1,5 @@
+---
+"pnpm": patch
+---
+
+Fixed `pnpm add bar@catalog:custom` writing an invalid default catalog entry when `catalogMode` is `prefer` or `strict` [#19388](https://github.com/pnpm/pnpm/issues/19388).
diff --git a/pnpm/crates/cli/tests/suite/add/workspace.rs b/pnpm/crates/cli/tests/suite/add/workspace.rs
index 5b6135b58f..78d3471050 100644
--- a/pnpm/crates/cli/tests/suite/add/workspace.rs
+++ b/pnpm/crates/cli/tests/suite/add/workspace.rs
@@ -8,6 +8,11 @@ use super::{
     write_json,
     write_workspace_with_local_fixtures,
 };
+use crate::_utils::{
+    ManifestDeps,
+    WorkspaceFixture,
+    set_dependency,
+};
 use assert_cmd::{
     assert::OutputAssertExt,
     cargo::CommandCargoExt,
@@ -514,6 +519,80 @@ fn a_bare_workspace_add_uses_the_local_package_and_saved_protocol_setting() {
     }
 }

+#[test]
+fn add_keeps_the_requested_catalog_when_no_existing_entry_applies() {
+    let named = "catalogs:\n  custom:\n    bar: 1.0.0\n";
+    let default = "catalog:\n  bar: 1.0.0\n";
+    for (mode, catalogs, requested, previous) in [
+        ("prefer", named, "catalog:custom", None),
+        ("strict", named, "catalog:custom", None),
+        ("manual", named, "catalog:custom", Some("catalog:gone")),
+        ("prefer", named, "catalog:custom", Some("catalog:gone")),
+        ("strict", named, "catalog:custom", Some("catalog:gone")),
+        ("strict", named, "catalog: custom", None),
+        ("strict", default, "catalog:default", None),
+    ] {
+        let settings = format!("{}catalogMode: {mode}\n{catalogs}", linking_settings(None));
+        let (root, app) =
+            workspace_with_lib(&settings, &[("bar", "1.0.0")], "packages/app/package.json");
+        if let Some(spec) = previous {
+            set_dependency(&app, "dependencies", "bar", spec);
+        }
+        let yaml = app.join("../../pnpm-workspace.yaml");
+        let before = std::fs::read(&yaml).unwrap();
+
+        add_in(&app, &format!("bar@{requested}"));
+
+        assert_eq!(saved_spec(&app, "bar").as_deref(), Some(requested));
+        assert_workspace_yaml_unchanged(&yaml, &before);
+        drop(root);
+    }
+}
+
+#[test]
+fn an_invalid_catalog_reference_fails_before_other_catalog_edits() {
+    const FOO: &str = "@pnpm.e2e/foo";
+    const PEER: &str = "@pnpm.e2e/peer-a";
+    let fixture = WorkspaceFixture::new();
+    fixture.write_root_manifest("root", ManifestDeps::default());
+    fixture.append_workspace_yaml(&format!(
+        "catalogMode: prefer\ncatalogPrune: true\ncatalog:\n  '{FOO}': ^1.0.0\ncatalogs:\n  custom:\n    '{PEER}': 1.0.0\n",
+    ));
+    let app = fixture.project(
+        "app",
+        "app",
+        ManifestDeps { prod: &[(FOO, "catalog:"), (PEER, "catalog:custom")], ..Default::default() },
+    );
+    fixture.run(["install", "--lockfile-only"]);
+    let yaml = fixture.workspace.join("pnpm-workspace.yaml");
+    let before = std::fs::read(&yaml).unwrap();
+
+    let output = fixture.command_at(
+        &app,
+        [
+            "add",
+            &format!("{FOO}@1.1.0"),
+            &format!("{PEER}@catalog:missing"),
+            "--save-exact",
+            "--lockfile-only",
+        ],
+    );
+    let stderr = String::from_utf8_lossy(&output.stderr);
+    assert!(
+        !output.status.success() && stderr.contains("ERR_PNPM_CATALOG_ENTRY_NOT_FOUND_FOR_SPEC"),
+        "{stderr}",
+    );
+    assert_eq!(saved_spec(&app, PEER).as_deref(), Some("catalog:custom"));
+    assert_workspace_yaml_unchanged(&yaml, &before);
+    fixture.run(["install", "--frozen-lockfile", "--lockfile-only"]);
+}
+
+fn assert_workspace_yaml_unchanged(path: &std::path::Path, before: &[u8]) {
+    let after = std::fs::read(path).unwrap();
+    dbg!(before, &after);
+    assert_eq!(after.as_slice(), before);
+}
+
 #[test]
 fn a_workspace_add_at_a_dist_tag_keeps_the_local_package_over_a_matching_catalog_entry() {
     const LIB: &str = "@pnpm.e2e/ws-tagged";
diff --git a/pnpm/crates/package-manager/src/add.rs b/pnpm/crates/package-manager/src/add.rs
index 980aa5fda9..e45f08b571 100644
--- a/pnpm/crates/package-manager/src/add.rs
+++ b/pnpm/crates/package-manager/src/add.rs
@@ -119,6 +119,9 @@ pub enum AddError {
     #[diagnostic(transparent)]
     InvalidCatalogsConfiguration(#[error(source)] InvalidCatalogsConfigurationError),

+    #[diagnostic(transparent)]
+    CatalogReference(#[error(source)] pnpm_catalogs_resolver::CatalogResolutionError),
+
     /// `catalogMode: strict` and the added version disagreed with the
     /// catalog entry for that package.
     #[diagnostic(transparent)]
diff --git a/pnpm/crates/package-manager/src/add/selector.rs b/pnpm/crates/package-manager/src/add/selector.rs
index 4db7e4ba95..24e72e2531 100644
--- a/pnpm/crates/package-manager/src/add/selector.rs
+++ b/pnpm/crates/package-manager/src/add/selector.rs
@@ -10,6 +10,12 @@ use super::{
         split_name_spec,
     },
 };
+use pnpm_catalogs_resolver::{
+    CatalogAnchor,
+    CatalogResolutionResult,
+    WantedDependency,
+    resolve_from_catalog,
+};
 use pnpm_package_manifest::PackageManifest;
 use pnpm_reporter::LogEvent;
 use pnpm_tool_protocol::{
@@ -47,6 +53,16 @@ impl AddSelector {
             }
             _ => None,
         };
+        // Validate explicit references before any project can write or prune catalog entries.
+        if let (Some(alias), Some(bare_specifier)) = (parsed.alias, parsed.bare_specifier)
+            && let CatalogResolutionResult::Misconfiguration(invalid) = resolve_from_catalog(
+                inputs.catalogs,
+                &WantedDependency { alias, bare_specifier },
+                CatalogAnchor::AsWritten,
+            )
+        {
+            return Err(AddError::CatalogReference(invalid.error));
+        }
         Ok(Self { protocol, aliasless })
     }

diff --git a/pnpm/crates/package-manager/src/catalog_mode.rs b/pnpm/crates/package-manager/src/catalog_mode.rs
index 40e6ebbd5b..1c5e071350 100644
--- a/pnpm/crates/package-manager/src/catalog_mode.rs
+++ b/pnpm/crates/package-manager/src/catalog_mode.rs
@@ -140,23 +140,29 @@ pub(crate) fn decide_catalog_outcome(
         return Ok(CatalogDecisionOutcome { decision: CatalogDecision::KeepDirect, warning: None });
     }

-    let catalog_name = per_dep_catalog_name(dep.prev_specifier, save_catalog_name);
-    let catalog_specifier = if catalog_name == DEFAULT_CATALOG_NAME {
-        "catalog:".to_string()
-    } else {
-        format!("catalog:{catalog_name}")
-    };
-
-    if dep.bare_specifier == catalog_specifier {
+    let requested = parse_catalog_protocol(dep.bare_specifier);
+    let catalog_name = per_dep_catalog_name(dep.prev_specifier, requested.or(save_catalog_name));
+    // An old catalog can constrain a re-add only if it still lists this package.
+    if requested.is_some_and(|name| {
+        name == catalog_name
+            || catalogs
+                .get(catalog_name)
+                .is_none_or(|entries| !entries.contains_key(dep.alias))
+    }) {
         return Ok(CatalogDecisionOutcome {
             decision: CatalogDecision::Catalog {
-                manifest_specifier: catalog_specifier,
+                manifest_specifier: dep.bare_specifier.to_string(),
                 updated_entry: None,
             },
             warning: None,
         });
     }

+    let catalog_specifier = if catalog_name == DEFAULT_CATALOG_NAME {
+        "catalog:".to_string()
+    } else {
+        format!("catalog:{catalog_name}")
+    };
     decide_catalog_entry(catalog_mode, catalogs, dep, prefix, catalog_name, catalog_specifier)
 }

```

</details>
