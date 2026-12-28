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

**Keep the catalog reference in the project manifest and the version in the catalog.**

[The catalog decision](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/package-manager/src/catalog_mode.rs#L128-L190) currently chooses a destination from the previous specifier or configured save target, then recognizes only the exact reference to that destination. On a first add the destination is the default catalog, so the named reference can become its value.

The add command checks explicit references with pnpm's catalog resolver before it can change the workspace catalogs. A valid reference stays in the project manifest. A missing or recursive entry in the default catalog stays untouched. An add can repair a stale reference when its old catalog no longer lists the package. When there is no catalog edit to validate, install can apply overrides in all three modes.

With the patch, the original command saved `catalog:custom` and left the YAML unchanged in all three modes. A missing catalog still failed with `ERR_PNPM_CATALOG_ENTRY_NOT_FOUND_FOR_SPEC`. Requesting a recursive entry still failed validation. In both failure cases the manifest and workspace file were untouched.

An existing entry in a different save target still triggers the usual version check. For example, if `custom.bar` is `1.0.0` and `tools.bar` is `2.0.0`, `pnpm add bar@catalog:custom --save-catalog-name=tools` still fails in `strict` mode and warns in `prefer` mode. When adding an explicit catalog reference for the first time, a different target named with `--save-catalog-name` must have an entry for the requested package. For a re-add, an existing catalog reference determines which catalog to check.

The regression tests also cover a command that updates one dependency and requests a missing catalog entry for another. With pruning enabled, the failed command leaves the old catalog ranges in place and a frozen install still succeeds.

The check only covers the reference itself. With `catalogPrune: true`, switching between two valid entries in `manual` or `prefer` can still remove the old entry if offline resolution fails with `ERR_PNPM_NO_OFFLINE_META`. I reproduced this on 12.31.0 and with the patch.

<details>
<summary>View the patch and regression tests</summary>

This diff matches [`55e2593d93`](https://github.com/pnpm/pnpm/commit/55e2593d9349c9d595e12a8d70d0795e3ddcb279) against [`b5cc546161`](https://github.com/pnpm/pnpm/commit/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8). To check it against that base, save it as `07-catalog-write.patch` with a final newline and run `git apply --check 07-catalog-write.patch`.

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
index 5b6135b58f..b065c6d9ad 100644
--- a/pnpm/crates/cli/tests/suite/add/workspace.rs
+++ b/pnpm/crates/cli/tests/suite/add/workspace.rs
@@ -8,6 +8,12 @@ use super::{
     write_json,
     write_workspace_with_local_fixtures,
 };
+use crate::_utils::{
+    ManifestDeps,
+    WorkspaceFixture,
+    pnpm_in,
+    set_dependency,
+};
 use assert_cmd::{
     assert::OutputAssertExt,
     cargo::CommandCargoExt,
@@ -514,6 +520,123 @@ fn a_bare_workspace_add_uses_the_local_package_and_saved_protocol_setting() {
     }
 }

+#[test]
+fn add_keeps_the_requested_catalog_when_no_existing_entry_applies() {
+    let named = "catalogs:\n  custom:\n    bar: 1.0.0\n";
+    let default = "catalog:\n  bar: 1.0.0\n";
+    let other_entry = format!("catalog:\n  foo: 2.0.0\n{named}");
+    let recursive = format!("catalog:\n  bar: catalog:gone\n{named}");
+    let other_target = format!("saveCatalogName: tools\n{named}");
+    let overridden = "overrides:\n  bar: 1.0.0\n";
+    let with_pruning = format!("catalogPrune: true\n{overridden}");
+    let same_target = format!("saveCatalogName: custom\n{overridden}");
+    for (mode, catalogs, requested, previous) in [
+        ("prefer", named, "catalog:custom", None),
+        ("strict", named, "catalog:custom", None),
+        ("manual", named, "catalog:custom", Some("catalog:gone")),
+        ("manual", overridden, "catalog:missing", None),
+        ("manual", with_pruning.as_str(), "catalog:missing", None),
+        ("prefer", overridden, "catalog:", None),
+        ("strict", overridden, "catalog:", None),
+        ("strict", same_target.as_str(), "catalog:custom", None),
+        ("prefer", named, "catalog:custom", Some("catalog:gone")),
+        ("strict", named, "catalog:custom", Some("catalog:gone")),
+        ("strict", other_entry.as_str(), "catalog:custom", Some("catalog:")),
+        ("prefer", recursive.as_str(), "catalog:custom", None),
+        ("prefer", other_target.as_str(), "catalog:custom", Some("catalog:custom")),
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
+fn strict_add_rejects_a_reference_that_conflicts_with_the_save_catalog() {
+    let settings = format!(
+        "{}catalogMode: strict\ncatalogs:\n  custom:\n    bar: 1.0.0\n  tools:\n    bar: 2.0.0\n",
+        linking_settings(None),
+    );
+    let (_root, app) =
+        workspace_with_lib(&settings, &[("bar", "1.0.0")], "packages/app/package.json");
+    for (target, error) in [
+        ("tools", "ERR_PNPM_CATALOG_VERSION_MISMATCH"),
+        (" tools ", "ERR_PNPM_CATALOG_VERSION_MISMATCH"),
+        ("missing", "ERR_PNPM_CATALOG_ENTRY_NOT_FOUND_FOR_SPEC"),
+    ] {
+        let output = pnpm_in(&app)
+            .with_args([
+                "add",
+                "bar@catalog:custom",
+                "--save-catalog-name",
+                target,
+                "--lockfile-only",
+            ])
+            .output()
+            .unwrap();
+        let stderr = String::from_utf8_lossy(&output.stderr);
+        assert!(!output.status.success() && stderr.contains(error), "{stderr}");
+        assert_eq!(saved_spec(&app, "bar"), None);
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
diff --git a/pnpm/crates/package-manager/src/add/manifest.rs b/pnpm/crates/package-manager/src/add/manifest.rs
index 6740a62f6d..fa6f06587a 100644
--- a/pnpm/crates/package-manager/src/add/manifest.rs
+++ b/pnpm/crates/package-manager/src/add/manifest.rs
@@ -313,6 +313,15 @@ pub(super) async fn prepare_manifest<Reporter: self::Reporter>(
     let types_dependencies =
         resolve_types_dependencies::<Reporter>(manifest, inputs, &resolved_dependencies).await?;

+    let updates_catalogs = resolved_dependencies
+        .iter()
+        .chain(&types_dependencies)
+        .any(|dep| !dep.updated_catalogs.is_empty());
+    // Entries created by this add are not in the workspace catalogs yet.
+    for dep in resolved_dependencies.iter().filter(|dep| dep.updated_catalogs.is_empty()) {
+        super::specifier::validate_catalog_reference(dep, manifest, inputs, updates_catalogs)?;
+    }
+
     emit_initial_package_manifest::<Reporter>(manifest);

     for dependency in &resolved_dependencies {
diff --git a/pnpm/crates/package-manager/src/add/specifier.rs b/pnpm/crates/package-manager/src/add/specifier.rs
index a10a3ef822..f9453994fb 100644
--- a/pnpm/crates/package-manager/src/add/specifier.rs
+++ b/pnpm/crates/package-manager/src/add/specifier.rs
@@ -28,6 +28,13 @@ use crate::{
         runtime_save_specifier,
     },
 };
+use pnpm_catalogs_protocol_parser::parse_catalog_protocol;
+use pnpm_catalogs_resolver::{
+    CatalogAnchor,
+    CatalogResolutionResult,
+    WantedDependency,
+    resolve_from_catalog,
+};
 use pnpm_catalogs_types::Catalogs;
 use pnpm_package_manifest::{
     DependencyGroup,
@@ -279,6 +286,40 @@ pub(super) async fn bare_save_specifier(
     }
     registry_save_specifier(package_name, explicit_spec, prev_specifier, manifest, inputs).await
 }
+
+pub(super) fn validate_catalog_reference(
+    dependency: &ResolvedAddedDependency,
+    manifest: &PackageManifest,
+    inputs: &AddResolveInputs<'_, '_>,
+    updates_catalogs: bool,
+) -> Result<(), AddError> {
+    let Some(requested) = parse_catalog_protocol(&dependency.manifest_specifier) else {
+        return Ok(());
+    };
+    let alias = &dependency.package_name;
+    let previous = declared_specifier(manifest, alias);
+    let previous = previous.as_deref().and_then(parse_catalog_protocol);
+    let target = inputs.owned.save_catalog_name
+        .as_deref()
+        .filter(|name| previous.is_none() && name.trim() != requested);
+    let prunes_previous =
+        inputs.add.config.catalog_prune && previous.is_some_and(|name| name != requested);
+    // Without a catalog change, install can apply overrides before resolving the reference.
+    if !updates_catalogs && !prunes_previous && target.is_none() {
+        return Ok(());
+    }
+    for name in std::iter::once(requested).chain(target) {
+        let dep =
+            WantedDependency { alias: alias.clone(), bare_specifier: format!("catalog:{name}") };
+        if let CatalogResolutionResult::Misconfiguration(invalid) =
+            resolve_from_catalog(inputs.catalogs, &dep, CatalogAnchor::AsWritten)
+        {
+            return Err(AddError::CatalogReference(invalid.error));
+        }
+    }
+    Ok(())
+}
+
 /// [`bare_save_specifier`] for a plain registry selector.
 async fn registry_save_specifier(
     package_name: &str,
diff --git a/pnpm/crates/package-manager/src/catalog_mode.rs b/pnpm/crates/package-manager/src/catalog_mode.rs
index 40e6ebbd5b..d82fd94b49 100644
--- a/pnpm/crates/package-manager/src/catalog_mode.rs
+++ b/pnpm/crates/package-manager/src/catalog_mode.rs
@@ -146,36 +146,37 @@ pub(crate) fn decide_catalog_outcome(
     } else {
         format!("catalog:{catalog_name}")
     };
-
-    if dep.bare_specifier == catalog_specifier {
+    let wanted =
+        WantedDependency { alias: dep.alias.to_string(), bare_specifier: catalog_specifier };
+    // Only a usable entry in another catalog can constrain an explicit reference.
+    let target = resolve_from_catalog(catalogs, &wanted, CatalogAnchor::AsWritten);
+    if let Some(requested) = parse_catalog_protocol(dep.bare_specifier) {
+        if let CatalogResolutionResult::Found(found) = target
+            && found.resolution.catalog_name != requested
+        {
+            return catalog_mismatch(catalog_mode, dep, prefix, &found.resolution.specifier);
+        }
         return Ok(CatalogDecisionOutcome {
             decision: CatalogDecision::Catalog {
-                manifest_specifier: catalog_specifier,
+                manifest_specifier: dep.bare_specifier.to_string(),
                 updated_entry: None,
             },
             warning: None,
         });
     }

-    decide_catalog_entry(catalog_mode, catalogs, dep, prefix, catalog_name, catalog_specifier)
+    decide_catalog_entry(catalog_mode, target, dep, prefix, catalog_name, wanted.bare_specifier)
 }

 fn decide_catalog_entry(
     catalog_mode: CatalogMode,
-    catalogs: &Catalogs,
+    target: CatalogResolutionResult,
     dep: &CatalogModeDep<'_>,
     prefix: &str,
     catalog_name: &str,
     catalog_specifier: String,
 ) -> Result<CatalogDecisionOutcome, CatalogVersionMismatchError> {
-    let wanted = WantedDependency {
-        alias: dep.alias.to_string(),
-        bare_specifier: catalog_specifier.clone(),
-    };
-    // The entry is compared against the specifier `pnpm add` was given
-    // and repeated back in a mismatch error, never installed from, so it
-    // reads best exactly as `pnpm-workspace.yaml` writes it.
-    let entry = match resolve_from_catalog(catalogs, &wanted, CatalogAnchor::AsWritten) {
+    let entry = match target {
         CatalogResolutionResult::Found(found) => found.resolution.specifier,
         _ => {
             return Ok(CatalogDecisionOutcome {
```

</details>
