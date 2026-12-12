import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path


KENLM_NAMES = ("lmplz", "build_binary", "query")
_REPO_ROOT = Path(__file__).resolve().parent.parent
_CACHE_DIR = Path(__file__).resolve().parent / ".test-deps"


def _cache_root():
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return _CACHE_DIR


def _venv_python(venv):
    for candidate in (venv / "bin" / "python", venv / "Scripts" / "python.exe"):
        if candidate.is_file():
            return candidate
    return None


def _venv_site_packages(venv):
    candidates = sorted(venv.glob("lib*/python*/site-packages"))
    return candidates[-1] if candidates else None


def _import_morfessor_from(path):
    if path is None:
        return None
    sys.path.insert(0, str(path))
    try:
        return importlib.import_module("morfessor")
    except Exception:
        sys.path.remove(str(path))
        return None


def ensure_morfessor():
    try:
        return importlib.import_module("morfessor")
    except ImportError:
        pass

    try:
        cache = _cache_root()
    except OSError:
        return None
    for venv in (cache / "venv",):
        module = _import_morfessor_from(_venv_site_packages(venv))
        if module is not None:
            return module

    venv = cache / "venv"
    try:
        python = _venv_python(venv)
        if python is None:
            subprocess.run(
                [sys.executable, "-m", "venv", str(venv)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120,
            )
            python = _venv_python(venv)
        if python is None:
            return None
        subprocess.run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-input",
                "-q",
                "morfessor==2.0.6",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=300,
        )
    except Exception:
        return None

    return _import_morfessor_from(_venv_site_packages(venv))


def _candidate_dirs():
    seen = set()
    candidates = [
        _CACHE_DIR / "kenlm" / "bin",
        _REPO_ROOT / "lm_validator" / "kenlm" / "build" / "bin",
        Path("/workspace/lm_validator/kenlm/build/bin"),
        Path("/workspace/corpus_foundation/lm_validator/vcpkg/installed/x64-linux/tools/kenlm"),
        Path("/workspace/kenlm_src/build/bin"),
        Path("/tmp/kenlm_src/build/bin"),
    ]
    for base in (Path("/workspace"), Path("/tmp")):
        for pattern in (
            "*/tools/kenlm/bin",
            "*/build/bin",
            "*/lm_validator/kenlm/build/bin",
        ):
            candidates.extend(base.glob(pattern))
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            yield candidate


def _has_kenlm(directory):
    try:
        return all((Path(directory) / name).is_file() for name in KENLM_NAMES)
    except OSError:
        return False


def _path_kenlm():
    resolved = [shutil.which(name) for name in KENLM_NAMES]
    if all(resolved):
        return Path(resolved[0]).resolve().parent
    return None


def _build_kenlm():
    try:
        cache = _cache_root()
    except OSError:
        return None
    source = cache / "kenlm-src"
    build = cache / "kenlm-build"
    bin_dir = cache / "kenlm" / "bin"
    try:
        if source.exists() and not (source / "CMakeLists.txt").is_file():
            shutil.rmtree(source)
        if not (source / "CMakeLists.txt").is_file():
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    "https://github.com/kpu/kenlm.git",
                    str(source),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=300,
            )
        subprocess.run(
            [
                "cmake",
                "-S",
                str(source),
                "-B",
                str(build),
                "-DKENLM_MAX_ORDER=6",
                "-DCMAKE_BUILD_TYPE=Release",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=300,
        )
        subprocess.run(
            [
                "cmake",
                "--build",
                str(build),
                "--target",
                *KENLM_NAMES,
                "--parallel",
                str(os.cpu_count() or 1),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=900,
        )
        bin_dir.mkdir(parents=True, exist_ok=True)
        for name in KENLM_NAMES:
            shutil.copy2(build / "bin" / name, bin_dir / name)
    except Exception:
        return None
    return bin_dir


def find_kenlm_bin(build=True):
    for candidate in _candidate_dirs():
        if _has_kenlm(candidate):
            return Path(candidate)
    found = _path_kenlm()
    if found is not None:
        return found
    if build:
        return _build_kenlm()
    return None
