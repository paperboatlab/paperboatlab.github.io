#!/usr/bin/env bash
# Build the whole site into _site/ and serve it: the same build the pages workflow runs.
#
#   ./site.sh                                  # clone into work/, build, serve on http://localhost:8000/
#   ./site.sh --local ~/Projects/paperboatlab  # build those checkouts' HEAD (an unmerged branch), clone the rest
#   ./site.sh --dev-only                       # dev only, no release branch or tags: faster
#   ./site.sh --no-serve [build.py options]    # build only (CI); other options go to build.py
set -euo pipefail
cd "$(dirname "$0")"

serve=1 port=8000 opts=()
while (($#)); do
  case $1 in
    --no-serve) serve=0 ;;
    --port) port=$2; shift ;;
    --local) opts+=(--local "$2"); shift ;;
    --dev-only) opts+=(--dev-only) ;;
    *) break ;;
  esac
  shift
done

python=python3   # Sphinx and Shibuya build the toolkits' docs
if ! $python -c 'import sphinx, shibuya' 2>/dev/null; then
  [ -x .venv/bin/python ] || python3 -m venv .venv
  python=.venv/bin/python
  $python -c 'import sphinx, shibuya' 2>/dev/null || $python -m pip install -q sphinx shibuya
fi
command -v ccache >/dev/null && export CMAKE_CXX_COMPILER_LAUNCHER=ccache CMAKE_C_COMPILER_LAUNCHER=ccache

$python build.py --work work --fetch ${opts[@]+"${opts[@]}"}

# The catalog tool, built from Simplicial's dev with every optional toolkit's dev beside the built-in ones.
rm -rf work/catalog-src
cp -a work/.trees/simplicial/dev work/catalog-src
for d in work/.trees/toolkit-*/dev/engine/toolkit/*; do cp -a "$d" work/catalog-src/engine/toolkit/; done
# The opencv toolkit compiles in only when OpenCV's development files are found (its CMake's PAPERBOAT_WITH_OPENCV), and
# the cache would keep a first OFF after they are installed: ask again on every run, and say so when they are missing,
# before the build, as its site fails without them (CI installs libopencv-dev).
cmake -S work/catalog-src/engine -B work/build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DPAPERBOAT_BUILD_TESTS=OFF -DPAPERBOAT_WITH_SUNDIALS=OFF -UPAPERBOAT_WITH_OPENCV
if grep -q '^PAPERBOAT_WITH_OPENCV:BOOL=OFF' work/build/CMakeCache.txt; then
  echo "site.sh: OpenCV's development files (core, imgproc, imgcodecs) aren't installed, so the opencv toolkit's site will" \
    "fail; the other sites build. Install them (opencv-devel on Fedora, libopencv-dev on Debian and Ubuntu, opencv on" \
    "Homebrew) and run site.sh again." >&2
fi
# Two jobs by default, so a local build leaves the machine usable; CI sets its own.
cmake --build work/build --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}"

url=https://paperboatlab.org/
((serve)) && url=http://localhost:$port/
$python build.py --work work --out _site --engine work/build/tools/paperboat-catalog --org-url "$url" ${opts[@]+"${opts[@]}"} "$@"

if ((serve)); then
  echo "Serving the site at $url (Ctrl+C stops)"
  exec $python -m http.server -d _site -b 127.0.0.1 "$port"
fi
