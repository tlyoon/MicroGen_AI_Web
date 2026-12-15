"""Bootstrap the protected HP native engineering workflow; source-only author checkouts cannot activate it."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


GIT = r"C:\Program Files\Git\cmd\git.exe"
GH = r"C:\Program Files\GitHub CLI\gh.exe"
GUARD = "scripts/Enter-PortableEngineeringSupervisor.py"


def ordinary_path(path):
    info = path.lstat()
    if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError("PORTABLE_REDIRECTED_OR_SHARED_PATH")
    return info


def exact_source(root):
    # A dedicated checkout has a local .git directory and no external index.
    for path in (root, *root.parents, root / ".git"):
        if not stat.S_ISDIR(ordinary_path(path).st_mode):
            raise ValueError("PORTABLE_DEDICATED_SOURCE_REQUIRED")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0")

    def git(*args):
        result = subprocess.run([GIT, "--no-replace-objects", "-C", str(root),
                                 "-c", "core.fsmonitor=false", *args], env=env,
                                capture_output=True, check=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.stderr:
            raise ValueError("PORTABLE_SOURCE_READ_UNEXPECTED_STDERR")
        return result.stdout

    head, tree = git("rev-parse", "HEAD", "HEAD^{tree}").decode("ascii").splitlines()
    entries = {}
    for row in git("ls-tree", "-rz", tree).split(b"\x00")[:-1]:
        metadata, name = row.split(b"\t", 1)
        mode, kind, blob = metadata.decode("ascii").split()
        name = name.decode("utf-8")
        if mode not in ("100644", "100755") or kind != "blob" or name in entries:
            raise ValueError("PORTABLE_NONREGULAR_SOURCE_TREE")
        entries[name] = blob
    files = {}
    def walk_error(error):
        raise error

    for folder, dirs, names in os.walk(root, onerror=walk_error):
        here = Path(folder)
        if here == root:
            dirs.remove(".git")
        for name in dirs:
            ordinary_path(here / name)
        for name in names:
            path = here / name
            relative = path.relative_to(root).as_posix()
            info = ordinary_path(path)
            if relative not in entries or info.st_size > 32 * 1024 * 1024:
                raise ValueError("PORTABLE_UNEXPECTED_INSTALLED_SOURCE_FILE")
            raw = path.read_bytes()
            blob = hashlib.sha1(f"blob {len(raw)}\x00".encode("ascii") + raw).hexdigest()
            if blob != entries[relative]:
                raise ValueError("PORTABLE_INSTALLED_SOURCE_BYTES_CHANGED")
            files[relative] = hashlib.sha256(raw).hexdigest()
    if files.keys() != entries.keys():
        raise ValueError("PORTABLE_INSTALLED_SOURCE_INCOMPLETE")
    return {"head": head, "tree": tree, "files": files}


def protected_source(manifest):
    # Establish remote source identity before importing a single checkout module.
    raw = subprocess.run([GH, "api", "--hostname", "github.com", "--method", "GET", "repos/tlyoon/MicroGen_AI_Web/branches/main"],
                         capture_output=True, check=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
    if raw.stderr or not 0 < len(raw.stdout) <= 128 * 1024:
        raise ValueError("PORTABLE_PROTECTED_BOOTSTRAP_READ_UNAVAILABLE")
    branch = json.loads(raw.stdout.decode("utf-8"))
    commit = branch["commit"]
    if (branch["name"] != "main" or branch["protected"] is not True
            or commit["sha"] != manifest["head"] or commit["commit"]["tree"]["sha"] != manifest["tree"]):
        raise ValueError("PORTABLE_BOOTSTRAP_PROTECTED_SOURCE_MISMATCH")


def main():
    try:
        if not (os.name == "nt" and sys.flags.isolated and sys.flags.no_site
                and sys.dont_write_bytecode and sys.version_info[:2] == (3, 12)):
            raise ValueError("PORTABLE_NATIVE_ISOLATED_PYTHON312_REQUIRED")
        guard = Path(__file__).absolute()
        if guard.name != "Enter-PortableEngineeringSupervisor.py" or guard.parent.name != "owner-guard":
            raise ValueError("PORTABLE_INSTALLED_GUARD_REQUIRED")
        home = guard.parent.parent
        ordinary_path(guard.parent)
        ordinary_path(guard)
        source = home / "source"
        manifest = exact_source(source)
        protected_source(manifest)
        if hashlib.sha256(guard.read_bytes()).hexdigest() != manifest["files"][GUARD]:
            raise ValueError("PORTABLE_BOOTSTRAP_GUARD_BYTES_CHANGED")
        sys.path.insert(0, str(source))
        from selenium_pipeline.development_hp_native_adapter_v1 import entry as execute

        return execute(home, manifest, exact_source)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, ImportError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        raw = (json.dumps({"status": "HELD_PORTABLE_BOOTSTRAP", "reason": reason}) + "\n").encode("utf-8")
        if sys.stdout is not None:
            sys.stdout.buffer.write(raw)
        elif "home" in locals() and "manifest" in locals():
            # Imported only after exact protected-source verification. A held
            # windowless bootstrap leaves an ordinary-owner ACL-checked receipt.
            from selenium_pipeline.development_hp_native_adapter_v1 import bootstrap_hold
            bootstrap_hold(home, raw)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
