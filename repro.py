#!/usr/bin/env python3
"""Check whether an explicit catalog reference is written into the default catalog."""

import argparse
import difflib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def reproduce(pnpm, root, env, mode):
    project = root / mode
    project.mkdir()
    manifest = project / "package.json"
    manifest.write_text('{"name":"app","version":"1.0.0"}\n')
    (project / "bar").mkdir()
    (project / "bar" / "package.json").write_text('{"name":"bar","version":"1.0.0"}\n')
    config = project / "pnpm-workspace.yaml"
    original = (
        "packages: ['bar']\nlinkWorkspacePackages: true\n"
        f"catalogMode: {mode}\ncatalogs:\n  custom:\n    bar: 1.0.0\n"
    )
    config.write_text(original)
    result = subprocess.run([pnpm, "add", "-w", "bar@catalog:custom", "--offline", "--ignore-scripts"],
                            cwd=project, env=env, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    app = json.loads(manifest.read_text())
    print(f"{mode} exit code: {result.returncode}, dependencies: {app.get('dependencies')}")
    if result.returncode:
        print(result.stdout)
        if "ERR_PNPM_CATALOG_ENTRY_INVALID_RECURSIVE_DEFINITION" not in result.stdout:
            result.check_returncode()
    diff = difflib.unified_diff(original.splitlines(True), config.read_text().splitlines(True),
                                "before/pnpm-workspace.yaml", "after/pnpm-workspace.yaml")
    print("".join(diff) or "No workspace YAML changes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pnpm", nargs="?", default="pnpm")
    executable = shutil.which(parser.parse_args().pnpm)
    if not executable:
        parser.error("pnpm executable not found")
    pnpm = os.path.abspath(executable)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = dict(PATH=os.environ["PATH"], HOME=tmp, TMPDIR=tmp,
                   XDG_CACHE_HOME=str(root / "cache"), XDG_DATA_HOME=str(root / "data"),
                   XDG_CONFIG_HOME=str(root / "config"))
        print("pnpm", subprocess.check_output([pnpm, "--version"], cwd=root, env=env, text=True).strip())
        for mode in ("prefer", "strict", "manual"):
            reproduce(pnpm, root, env, mode)
