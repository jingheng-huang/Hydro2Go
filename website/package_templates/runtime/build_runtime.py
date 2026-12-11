#!/usr/bin/env python3
"""Build the ready-to-run Hydro2Go runtime for this computer's platform.

    python build_runtime.py --version 2026.12.1 --out dist/

1. micromamba creates the environment from environment.yml (next to this file).
2. Everything the model cannot reach is removed: the libraries that no Python
   extension module, GDAL plugin or kept program links to (otool -L on macOS,
   the PE import tables on Windows), headers, static libraries, docs, Qt
   plugins, test data and JupyterLab's test tool Galata. PCRaster pulls in Qt
   and LLVM through its Aguila viewer; only QtCore (linked by PCRaster's data
   layer) is reachable. No path below the runtime folder may be longer than
   MAX_RELATIVE_PATH (Windows path limit).
3. conda-pack packs what is left (tar.gz on macOS, zip on Windows) with its
   conda-unpack script, which the launcher runs after unpacking.
4. The archive is unpacked into a folder with a space in its name and the
   import test runs there, then a small notebook runs in the runtime's own
   Jupyter kernel. --model DIR additionally runs that Runmodel with the
   unpacked runtime and, with --reference DIR, compares its output.

The launcher starts Jupyter with "python -m notebook" (the jupyter* programs
of bin/ and Scripts/ are removed); share/jupyter, etc/jupyter and matplotlib's
mpl-data are kept.

Needs micromamba (--micromamba or on PATH) and, in the Python running this
script, conda-pack (and pefile on Windows). Writes <archive>, and
<platform>.json with the file name, sha256 and size for release.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
IS_WINDOWS = os.name == "nt"
IS_MACOS = sys.platform == "darwin"
IMPORT_TEST = ("import pcraster, numpy, pandas, scipy, netCDF4, xarray, rasterio, fiona, geopandas, "
               "rioxarray, rasterstats, openpyxl, xlrd, pyproj, pyemu\n"
               "import notebook, jupyterlab, nbconvert, nbclient, ipykernel, zmq, jinja2, matplotlib\n"
               "from osgeo import gdal\n"
               "assert gdal.GetDriverByName('PCRaster') and gdal.GetDriverByName('netCDF')\n"
               "print('imports OK, GDAL', gdal.__version__, '| Jupyter Notebook', notebook.__version__,\n"
               "      '| matplotlib', matplotlib.__version__)\n")
# Notebook run by the runtime's python3 kernel: kernelspec, ZeroMQ, inline matplotlib backend, mpl-data fonts.
NOTEBOOK_TEST = r'''
import os, sys
import nbformat
from nbclient import NotebookClient
cell = """import sys
import matplotlib.pyplot as plt
from matplotlib import font_manager
fig, ax = plt.subplots()
ax.plot([0, 1], [0, 1])
ax.set_title("Discharge (m$^{3}$ s$^{-1}$)")
plt.show()
print(sys.prefix)
print(font_manager.findfont("DejaVu Sans", fallback_to_default=False))"""
book = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(cell)])
NotebookClient(book, timeout=600, kernel_name="python3").execute()
outputs = book.cells[0].outputs
lines = "".join(o.get("text", "") for o in outputs if o.get("output_type") == "stream").splitlines()
assert any("image/png" in o.get("data", {}) for o in outputs), outputs
assert len(lines) == 2 and os.path.samefile(lines[0], sys.prefix), (lines, sys.prefix)
assert os.path.isfile(lines[1]) and "mpl-data" in lines[1], lines
print("notebook test OK: the kernel runs in", sys.prefix)
'''
# GDAL plugins kept: raster formats the model may read. All other plugins
# (PDF, TileDB, PostGIS, KEA, FITS, HDF4, ADBC, XLS) pull in large libraries.
KEEP_PLUGINS = {"gdal_netCDF", "gdal_HDF5", "gdal_GRIB", "gdal_JP2OpenJPEG"}
KEEP_PROGRAM = re.compile(r"^(python(3(\.\d+)?)?|pythonw|gdal\w*(\.py)?|ogr2ogr|ogrinfo)(\.exe)?$", re.I)
# Libraries loaded by name at run time instead of being linked.
DLOPEN_LIBRARY = re.compile(
    r"^(lib)?(proj|sqlite3|spatialite|expat|ssl|crypto|ffi|z|zlib|openblas|blas|cblas|lapack|vcruntime|msvcp|ucrtbase)",
    re.I)
REMOVE_DIRS = [
    "include", "mkspecs", "translations", "qml", "plugins", "doc", "phrasebooks",
    "etc/conda/test-files", "lib/gstreamer-1.0", "lib/cmake", "lib/pkgconfig", "lib/girepository-1.0",
    "share/doc", "share/man", "share/info", "share/qt", "share/gir-1.0", "share/locale", "share/poppler",
    "share/gtk-doc", "share/terminfo", "share/extension", "share/postgresql",
    "Library/include", "Library/mkspecs", "Library/translations", "Library/qml", "Library/plugins",
    "Library/doc", "Library/cmake", "Library/share/doc", "Library/share/man", "Library/share/qt",
    "Library/share/locale", "Library/share/poppler", "Library/share/gir-1.0", "Library/share/terminfo",
    "Library/share/cmake", "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip", "tcl",
]


# Longest path below the runtime folder [characters]: %LOCALAPPDATA%\Hydro2Go\runtime\<version>\ plus this
# must stay below the Windows limit of 260 characters.
MAX_RELATIVE_PATH = 150
# JupyterLab's UI test tool (the longest file names of the runtime).
REMOVE_SITE_PACKAGES = ["jupyterlab/galata"]


def platform_name() -> str:
    machine = os.uname().machine if hasattr(os, "uname") else os.environ.get("PROCESSOR_ARCHITECTURE", "")
    arch = "arm64" if machine.lower() in {"arm64", "aarch64"} else "x64"
    system = "windows" if IS_WINDOWS else "macos" if IS_MACOS else "linux"
    return f"{system}-{arch}"


def remove(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        size = path.lstat().st_size
        path.unlink()
        return size
    if path.is_dir():
        size = sum(p.lstat().st_size for p in path.rglob("*") if p.is_file() or p.is_symlink())
        shutil.rmtree(path)
        return size
    return 0


def site_packages(env: Path) -> Path:
    if IS_WINDOWS:
        return env / "Lib" / "site-packages"
    return next((env / "lib").glob("python3.*")) / "site-packages"


def linked_unix(path: Path, env: Path):
    out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True).stdout
    for line in out.splitlines()[1:]:
        name = line.strip().split(" (")[0]
        if name.startswith(("@rpath/", "@loader_path/", "@executable_path/")) or name.startswith(str(env)):
            yield name.rsplit("/", 1)[-1]


def linked_windows(path: Path, _env: Path):
    import pefile
    try:
        pe = pefile.PE(str(path), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                               pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
                                               pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
    except pefile.PEFormatError:
        return
    for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []) + getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", []):
        yield entry.dll.decode().lower()
    # Forwarded exports (libcblas.dll -> openblas.OPENBLAS_xxx or mkl_rt.xxx) load
    # their target DLL without an import table entry.
    exports = getattr(pe, "DIRECTORY_ENTRY_EXPORT", None)
    for symbol in (exports.symbols if exports else []):
        if symbol.forwarder:
            yield symbol.forwarder.decode().split(".", 1)[0].lower() + ".dll"


def prune(env: Path) -> None:
    removed = 0
    for rel in REMOVE_DIRS:
        removed += remove(env / rel)
    for pattern in ("**/*.a", "**/*.la", "**/*.prl", "Library/lib/*.lib", "libs/*.lib"):
        for path in list(env.glob(pattern)):
            removed += remove(path)
    sp = site_packages(env)
    for path in list(sp.glob("*/tests")) + list(env.rglob("__pycache__")):
        removed += remove(path)
    for rel in REMOVE_SITE_PACKAGES:
        removed += remove(sp / rel)
    if not IS_WINDOWS:
        python_lib = sp.parent
        for name in ("test", "idlelib", "tkinter", "turtledemo", "ensurepip"):
            removed += remove(python_lib / name)

    plugin_dir = env / ("Library/lib/gdalplugins" if IS_WINDOWS else "lib/gdalplugins")
    for path in list(plugin_dir.glob("*")):
        if path.suffix in {".dll", ".dylib", ".so"} and path.stem not in KEEP_PLUGINS:
            removed += remove(path)

    if IS_WINDOWS:
        lib_dirs = [env, env / "Library" / "bin", env / "DLLs"]
        program_dirs = [env, env / "Library" / "bin", env / "Scripts"]
        linked = linked_windows
        is_library = lambda p: p.suffix.lower() == ".dll"
        key = lambda name: name.lower()
    else:
        lib_dirs = [env / "lib"]
        program_dirs = [env / "bin"]
        linked = linked_unix
        is_library = lambda p: p.suffix in {".dylib", ".so"} or ".so." in p.name
        key = lambda name: name
    for folder in program_dirs:
        for path in list(folder.glob("*")):
            if path.is_file() and (IS_WINDOWS and path.suffix.lower() in {".exe", ".pdb", ".bat"} or not IS_WINDOWS) \
                    and not KEEP_PROGRAM.match(path.name):
                removed += remove(path)

    index = {}
    for folder in lib_dirs:
        for path in folder.glob("*"):
            if is_library(path):
                index.setdefault(key(path.name), path)
    roots = [p for folder in program_dirs for p in folder.glob("*") if p.is_file() and KEEP_PROGRAM.match(p.name)]
    roots += [p for p in sp.parent.rglob("*") if p.suffix in {".so", ".pyd", ".dylib", ".dll"}]
    roots += [p for p in plugin_dir.glob("*") if p.is_file()]
    # Libraries kept by name: what they link to is needed as well.
    roots += [p for folder in lib_dirs for p in folder.glob("*") if is_library(p) and DLOPEN_LIBRARY.match(p.name)]
    if IS_WINDOWS:
        roots += list((env / "DLLs").glob("*")) + list(env.glob("python*.dll"))
    seen: set[str] = set()
    stack = [p.resolve() for p in roots if p.exists()]
    while stack:
        for name in linked(stack.pop(), env):
            name = key(name)
            if name in seen:
                continue
            seen.add(name)
            target = index.get(name)
            if target is not None and target.exists():
                real = target.resolve()
                seen.add(key(real.name))
                stack.append(real)
    for folder in lib_dirs:
        for path in list(folder.glob("*")):
            if not is_library(path) or key(path.name) in seen or DLOPEN_LIBRARY.match(path.name):
                continue
            if path.is_symlink() and key(Path(os.path.realpath(path)).name) in seen:
                continue
            removed += remove(path)
    for path in list(env.rglob("*")):
        if path.is_symlink() and not path.exists():
            path.unlink()
    print(f"pruned {removed / 1e6:.0f} MB")
    longest = max((p.relative_to(env).as_posix() for p in env.rglob("*")), key=len)
    print(f"longest path in the runtime: {len(longest)} characters ({longest})")
    if len(longest) > MAX_RELATIVE_PATH:
        raise SystemExit(f"{longest}: {len(longest)} characters, more than {MAX_RELATIVE_PATH} "
                         "(Windows path limit in %LOCALAPPDATA%\\Hydro2Go\\runtime\\<version>)")


def folder_size(path: Path) -> int:
    return sum(p.lstat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pack(env: Path, archive: Path) -> None:
    import conda_pack
    packed = conda_pack.CondaEnv.from_prefix(str(env), ignore_missing_files=True)
    packed.files = [f for f in packed.files if os.path.lexists(os.path.join(env, f.target))]
    packed.pack(output=str(archive), format="zip" if archive.suffix == ".zip" else "tar.gz",
                force=True, compress_level=9, n_threads=-1, verbose=False)


def unpack_and_test(archive: Path, work: Path) -> Path:
    target = work / "unpacked runtime"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    shutil.unpack_archive(str(archive), str(target))
    if IS_WINDOWS:
        subprocess.run([str(target / "Scripts" / "conda-unpack.exe")], check=True)
        python = target / "python.exe"
    else:
        python = target / "bin" / "python"
        subprocess.run([str(python), str(target / "bin" / "conda-unpack")], check=True)
    from check_model_run import runtime_environment
    env = runtime_environment(prefix=target)
    subprocess.run([str(python), "-I", "-c", IMPORT_TEST], check=True, env=env)
    # As the launcher: the runtime's kernelspec before one in the user's Jupyter folder.
    subprocess.run([str(python), "-I", "-c", NOTEBOOK_TEST], check=True, cwd=str(work),
                   env={**env, "JUPYTER_PREFER_ENV_PATH": "1"})
    return python


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="runtime version, e.g. 2026.12.1")
    parser.add_argument("--out", type=Path, default=Path("dist"))
    parser.add_argument("--work", type=Path, default=None, help="build folder (default: a temporary folder)")
    parser.add_argument("--micromamba", default=os.environ.get("MAMBA_EXE") or shutil.which("micromamba"))
    parser.add_argument("--model", type=Path, help="Runmodel folder to run with the unpacked runtime")
    parser.add_argument("--reference", type=Path, help="reference output folder for --model")
    parser.add_argument("--rtol", default="1e-6", help="relative tolerance of the --reference comparison")
    args = parser.parse_args()
    if not args.micromamba:
        parser.error("micromamba was not found (use --micromamba)")

    plat = platform_name()
    work = (args.work or Path(tempfile.mkdtemp(prefix="hydro2go-runtime-"))).resolve()
    env = work / "env"
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f"sphy-runtime-{args.version}-{plat}.{'zip' if IS_WINDOWS else 'tar.gz'}"

    if env.exists():
        shutil.rmtree(env)
    os.environ.setdefault("MAMBA_ROOT_PREFIX", str(work / "mamba-root"))
    subprocess.run([args.micromamba, "create", "-y", "-q", "-p", str(env), "-f", str(HERE / "environment.yml")],
                   check=True)
    full_size = folder_size(env)
    prune(env)
    pruned_size = folder_size(env)
    pack(env, archive)
    python = unpack_and_test(archive, work)

    record = {"platform": plat, "file": archive.name, "sha256": sha256(archive), "size": archive.stat().st_size,
              "unpacked_size": pruned_size, "unpruned_size": full_size}
    (out / f"{plat}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2))

    if args.model:
        compare = [str(python), "-I", str(HERE / "check_model_run.py"), "--model", str(args.model)]
        if args.reference:
            compare += ["--reference", str(args.reference), "--rtol", args.rtol]
        subprocess.run(compare, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
