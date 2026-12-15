"""Reviewed HP Python312 dependency checks and a binary-only isolated repair.

The normal handler loads one tracked hash-bound manifest. Errors never choose
packages. The author uses fixtures or verifies existing dependencies; installation
is available only to an ordinary native independent reviewer.
"""
from __future__ import annotations

from email.parser import BytesParser
import importlib.metadata as metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import sys
import sysconfig
import zipfile

from .development_five_gates_v1 import require
from .development_hp_qa_process_v1 import encode, regular, sha, write_once


MANIFEST = "development_specs/hp_independent_qa_dependencies_20261212.json"
MANIFEST_SHA256 = "524ca44694454c44c6a216d12eb17f6e6b4956c2d8868899fa431973381e5d12"
IMPORTS = {
    "attrs": ["attrs"], "certifi": ["certifi"], "cffi": ["cffi", "_cffi_backend"],
    "h11": ["h11"], "idna": ["idna"], "outcome": ["outcome"],
    "psutil": ["psutil", "psutil._psutil_windows"], "pycparser": ["pycparser"],
    "pysocks": ["socks"], "selenium": ["selenium"], "sniffio": ["sniffio"],
    "sortedcontainers": ["sortedcontainers"], "trio-websocket": ["trio_websocket"],
    "trio": ["trio"], "typing-extensions": ["typing_extensions"],
    "urllib3": ["urllib3"], "websocket-client": ["websocket"], "wsproto": ["wsproto"],
}


def normalized(value):
    return re.sub(r"[-_.]+", "-", value).lower()


def source_tree(distribution):
    paths = distribution.files
    require(paths is not None, "QA_PACKAGE_RECORD_MISSING")
    result = {}
    root = Path(distribution.locate_file(".")).absolute()
    for name in paths:
        if Path(str(name)).suffix.lower() not in (".py", ".pyd"):
            continue
        path = Path(distribution.locate_file(name)).absolute()
        require(root in path.parents and ".." not in name.parts, "QA_PACKAGE_SOURCE_OUTSIDE_ROOT")
        result[str(name).replace("\\", "/")] = sha(regular(path).read_bytes())
    require(result, "QA_PACKAGE_SOURCE_MISSING")
    return sha(encode(result))


def load_manifest(repo):
    raw = regular(Path(repo) / MANIFEST).read_bytes()
    require(sha(raw) == MANIFEST_SHA256, "QA_DEPENDENCY_REVIEW_PIN_MISMATCH")
    manifest = json.loads(raw)
    require(manifest["schema_version"] == 1
            and manifest["project"] == "tlyoon/MicroGen_AI_Web"
            and manifest["machine"] == "HP"
            and {p["name"] for p in manifest["packages"]} == set(IMPORTS)
            and len(manifest["packages"]) == 18, "QA_DEPENDENCY_ALLOWLIST_MISMATCH")
    for package in manifest["packages"]:
        require(package["imports"] == IMPORTS[package["name"]]
                and re.fullmatch(r"[0-9a-f]{64}", package["wheel_sha256"])
                and re.fullmatch(r"[0-9a-f]{64}", package["metadata_sha256"])
                and re.fullmatch(r"[A-Za-z0-9_.+!-]+", package["version"]), "QA_DEPENDENCY_PIN_INVALID")
    return manifest


def interpreter_identity():
    return {"version": list(sys.version_info[:3]), "implementation": sys.implementation.name,
              "cache_tag": sys.implementation.cache_tag, "bits": struct.calcsize("P") * 8,
              "platform": sys.platform, "soabi": sysconfig.get_config_var("SOABI"),
              "executable_sha256": sha(regular(Path(sys.executable)).read_bytes())}


def check_interpreter(manifest):
    expected = manifest["python"]
    actual = interpreter_identity()
    require(actual == expected, "QA_PYTHON312_IDENTITY_OR_ABI_MISMATCH")
    require(actual["version"][:2] == [3, 12] and actual["platform"] == "win32"
            and actual["bits"] == 64, "QA_PYTHON312_WINDOWS_AMD64_REQUIRED")
    return actual


def check_runtime(manifest):
    """Verify existing pytest/pip code before importing either or invoking pip."""
    root = regular(Path(sys.executable).parent / "Lib" / "site-packages", directory=True)
    for pin in manifest["runtime"]:
        dist = metadata.distribution(pin["name"])
        body = regular(Path(dist._path) / "METADATA").read_bytes()
        require(Path(dist.locate_file(".")).absolute() == root and BytesParser().parsebytes(body)["Version"] == pin["version"]
                and sha(body) == pin["metadata_sha256"]
                and source_tree(dist) == pin["source_tree_sha256"], "QA_EXISTING_RUNTIME_PIN_MISMATCH")
    return {"status": "EXISTING_RUNTIME_VERIFIED", "root": str(root)}


def check_target(manifest, target, *, import_modules=True):
    """Run in a fresh child: never trust a sandbox-owned site-packages tree."""
    target = regular(target, directory=True)
    distributions = list(metadata.distributions(path=[str(target)]))
    found = {}
    for distribution in distributions:
        # importlib.metadata intentionally swallows some read failures and can
        # return empty headers. Read the original bytes explicitly so an ACL
        # denial stays PermissionError, never missing-module install authority.
        body = regular(Path(distribution._path) / "METADATA").read_bytes()
        parsed = BytesParser().parsebytes(body)
        require(type(parsed["Name"]) is str and type(parsed["Version"]) is str, "QA_DEPENDENCY_METADATA_MALFORMED")
        name = normalized(parsed["Name"])
        require(name not in found, "QA_DUPLICATE_PACKAGE_METADATA")
        found[name] = distribution
    require(len(found) == len(distributions), "QA_DUPLICATE_PACKAGE_METADATA")
    require(set(found) == {p["name"] for p in manifest["packages"]}, "QA_ISOLATED_PACKAGE_SET_MISMATCH")
    origins = {}
    for pin in manifest["packages"]:
        dist = found[pin["name"]]
        require(dist.version == pin["version"]
                and sha(regular(Path(dist._path) / "METADATA").read_bytes()) == pin["metadata_sha256"],
                "QA_DEPENDENCY_METADATA_VERSION_MISMATCH")
        for name, digest in pin["members"].items():
            path = target.joinpath(*PurePosixPath(name).parts)
            require(target in path.parents and sha(regular(path).read_bytes()) == digest,
                    "QA_DEPENDENCY_NATIVE_OR_SOURCE_BYTES_MISMATCH")
    if import_modules:
        import importlib
        sys.path.insert(0, str(target))
        for pin in manifest["packages"]:
            for module in pin["imports"]:
                loaded = importlib.import_module(module)
                origin = regular(Path(loaded.__file__).absolute())
                require(target in origin.parents, "QA_DEPENDENCY_IMPORT_SOURCE_MISMATCH")
                origins[module] = str(origin)
    return {"status": "ISOLATED_DEPENDENCIES_VERIFIED", "target": str(target), "imports": origins}


def verify_wheel(pin, path):
    raw = regular(path).read_bytes()
    require(Path(path).name.casefold() == pin["wheel"].casefold()
            and sha(raw) == pin["wheel_sha256"], "QA_WHEEL_HASH_MISMATCH")
    allowed = ("py3-none-any", "py2.py3-none-any", "cp312-cp312-win_amd64", "cp37-abi3-win_amd64")
    require(any(pin["wheel"].endswith(tag + ".whl") for tag in allowed), "QA_WHEEL_ABI_MISMATCH")
    with zipfile.ZipFile(path) as wheel:
        names, total = set(), 0
        for entry in wheel.infolist():
            name = PurePosixPath(entry.filename)
            require(not name.is_absolute() and all(p not in ("..", ".") and ":" not in p for p in name.parts)
                    and "\\" not in entry.filename and entry.filename not in names
                    and (entry.external_attr >> 16) & 0o170000 != 0o120000,
                    "QA_UNSAFE_WHEEL_MEMBER")
            names.add(entry.filename)
            total += entry.file_size
            require(total <= 128 * 1024 * 1024, "QA_WHEEL_EXPANSION_BOUND")
        meta = [name for name in names if name.endswith(".dist-info/METADATA")]
        require(len(meta) == 1, "QA_WHEEL_METADATA_AMBIGUOUS")
        body = wheel.read(meta[0])
        parsed = BytesParser().parsebytes(body)
        require(sha(body) == pin["metadata_sha256"] and normalized(parsed["Name"]) == pin["name"]
                and parsed["Version"] == pin["version"], "QA_WHEEL_METADATA_MISMATCH")
        for name, digest in pin["members"].items():
            require(name in names and sha(wheel.read(name)) == digest, "QA_WHEEL_NATIVE_SOURCE_PIN_MISMATCH")
    return path


def requirements(manifest):
    return "".join(p["name"] + "==" + p["version"] + " --hash=sha256:" + p["wheel_sha256"] + "\n"
                   for p in manifest["packages"])


def install_isolated(manifest, *, root, wheelhouse, run, allow_public=False):
    """One bounded operation; caller has already attested ordinary independent owner.

    Local wheels are copied by exact filename and hash. Optional public download
    is restricted to PyPI, binary wheels, no deps/config/cache or credentials.
    All installation occurs in a newly created target; no global pip mutation.
    """
    root = regular(root, directory=True)
    wheels, target = root / "wheels", root / "deps"
    wheels.mkdir()
    require(not target.exists(), "QA_DEPENDENCY_TARGET_REUSE")
    lock = root / "requirements.lock"
    write_once(lock, requirements(manifest).encode("ascii"))
    if wheelhouse is not None:
        wheelhouse = regular(wheelhouse, directory=True)
        for pin in manifest["packages"]:
            # Preserve reviewed PySocks capitalization while accepting Windows names.
            source = verify_wheel(pin, wheelhouse / pin["wheel"])
            write_once(wheels / pin["wheel"], source.read_bytes())
    else:
        require(allow_public, "QA_REVIEWED_WHEELHOUSE_UNAVAILABLE")
        result = run("download", ["download", "--index-url", "https://pypi.org/simple",
                     "--only-binary=:all:", "--no-deps", "--require-hashes", "--no-cache-dir",
                     "--disable-pip-version-check", "--no-input", "--keyring-provider", "disabled", "--dest", str(wheels), "-r", str(lock)])
        require(result["status"] == "TERMINAL" and result["terminal"]["terminal"]["exit_code"] == 0,
                "QA_DOWNLOAD_UNCERTAIN_OR_FAILED")
    for pin in manifest["packages"]:
        verify_wheel(pin, wheels / pin["wheel"])
    target.mkdir()
    result = run("install", ["install", "--no-index", "--find-links", str(wheels),
                 "--only-binary=:all:", "--no-deps", "--require-hashes", "--no-compile",
                 "--no-cache-dir", "--disable-pip-version-check", "--no-input", "--keyring-provider", "disabled", "--target", str(target), "-r", str(lock)])
    require(result["status"] == "TERMINAL" and result["terminal"]["terminal"]["exit_code"] == 0,
            "QA_INSTALL_UNCERTAIN_OR_FAILED")
    check_target(manifest, target, import_modules=False)
    return target
