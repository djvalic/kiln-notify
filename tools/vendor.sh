#!/bin/sh
# Rebuild python/ from tools/requirements.txt: pure-Python wheels from PyPI
# (any platform), PyYAML's pure-Python package from its source archive.
# The printer has no pip and no compiler; Kiln OS puts python/ on
# Moonraker's path while the plugin is enabled (plugin API 1.3).
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
grep -v '^#' "$HERE/tools/requirements.txt" | grep -vi '^pyyaml' > "$W/wheels.txt"
python3 -m pip download -q --no-deps --only-binary=:all: --platform any \
	--python-version 3.14 --implementation py -d "$W/dl" -r "$W/wheels.txt"
y=$(grep -i '^pyyaml==' "$HERE/tools/requirements.txt")
python3 -m pip download -q --no-deps --no-binary=:all: -d "$W/dl" "$y"
rm -rf "$HERE/python"; mkdir -p "$HERE/python"
for w in "$W"/dl/*.whl; do
	python3 -m zipfile -e "$w" "$HERE/python"
done
tar -xzf "$W"/dl/pyyaml-*.tar.gz -C "$W"
cp -r "$W"/pyyaml-*/lib/yaml "$HERE/python/"
cp "$W"/pyyaml-*/LICENSE "$HERE/python/yaml/LICENSE"
# Not used on the printer: Apprise's command line and its man page
rm -rf "$HERE"/python/bin "$HERE"/python/share
find "$HERE/python" -name __pycache__ -prune -exec rm -rf {} +
du -sh "$HERE/python"
