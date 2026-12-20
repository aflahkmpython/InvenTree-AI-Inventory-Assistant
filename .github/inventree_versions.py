"""Print the InvenTree versions to test, as a JSON list, for the matrix of the test job.

These are MIN_VERSION of the plugin, and the latest release of each minor version from MIN_VERSION
onwards, e.g. ["1.7.7", "1.7.9", "1.8.2"]. Drafts and pre-releases are not tested.

Reads the releases of InvenTree, as returned by the GitHub API, from standard input:

    gh api --paginate --slurp repos/inventree/InvenTree/releases | python .github/inventree_versions.py
"""

import json
import pathlib
import re
import sys

PLUGIN = pathlib.Path(__file__).parent.parent / "inventree_ai_inventory_assistant/plugin.py"
VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse(tag):
    match = VERSION.match(tag)
    return tuple(int(part) for part in match.groups()) if match else None


def versions(releases, minimum):
    stable = {
        parse(release["tag_name"]): release["tag_name"]
        for release in releases
        if not release["draft"] and not release["prerelease"] and parse(release["tag_name"])
    }
    latest = {}
    for version in sorted(stable):
        if version >= minimum:
            latest[version[:2]] = version
    selected = {minimum, *latest.values()}
    if minimum not in stable:
        sys.exit(f"MIN_VERSION {'.'.join(map(str, minimum))} is not a stable release of InvenTree")
    return [stable[version] for version in sorted(selected)]


if __name__ == "__main__":
    minimum = parse(re.search(r'MIN_VERSION = "([^"]+)"', PLUGIN.read_text()).group(1))
    # With --slurp, the pages of the response are a list of lists
    pages = json.load(sys.stdin)
    print(json.dumps(versions([release for page in pages for release in page], minimum)))
