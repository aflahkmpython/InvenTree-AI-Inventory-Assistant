"""Check that the packages in dist/ include the whole built web interface."""

import json
import pathlib
import sys
import tarfile
import zipfile

STATIC = pathlib.Path("inventree_ai_inventory_assistant/static")
MANIFEST = STATIC / ".vite/manifest.json"

chunks = json.loads(MANIFEST.read_text()).values()
expected = {MANIFEST.as_posix()} | {(STATIC / chunk["file"]).as_posix() for chunk in chunks}
for name in ("Dashboard", "Page", "Panel"):
    if not any(pathlib.PurePath(path).name.startswith(f"{name}-") for path in expected):
        sys.exit(f"{name} was not built")

wheels = list(pathlib.Path("dist").glob("*.whl"))
sources = list(pathlib.Path("dist").glob("*.tar.gz"))
if not wheels or not sources:
    sys.exit("dist/ must contain a wheel and a source archive")

for path in wheels + sources:
    if path.suffix == ".whl":
        files = set(zipfile.ZipFile(path).namelist())
    else:
        # Without the name of the top directory
        files = {name.partition("/")[2] for name in tarfile.open(path).getnames()}
    if missing := expected - files:
        sys.exit(f"{path} does not include {sorted(missing)}")
    print(f"{path}: {len(expected)} files of the web interface")
