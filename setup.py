#!/usr/bin/env python3
"""Install the pinned chart engine in a local virtual environment."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import shlex
import tempfile
import venv

from engine.config import EPHEMERIS_FILES, PYJHORA_COMMIT, PYJHORA_REPOSITORY, SWISSEPH_PACKAGE

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*args, cwd=ROOT, capture=False, env=None):
    return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=capture, env=env).stdout


def install_swiss_binding():
    environment = os.environ.copy()
    if os.name != "nt":
        for variable, fallback in (("CC", "gcc"), ("CXX", "g++")):
            configured = shlex.split(sysconfig.get_config_var(variable) or "")
            if variable not in environment and configured and not shutil.which(configured[0]) and shutil.which(fallback):
                environment[variable] = fallback
    try:
        run(PYTHON, "-m", "pip", "install", "--prefer-binary", f"pyswisseph=={SWISSEPH_PACKAGE}", env=environment)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Swiss Ephemeris installation failed. Use Python 3.11 with a published wheel or install the platform C/C++ toolchain.") from exc


def install_engine(local_source=None):
    if not shutil.which("git"):
        raise RuntimeError("Git is required to fetch the pinned PyJHora source.")
    from engine.installation_integrity import MANIFEST_NAME, write_manifest
    (VENV / MANIFEST_NAME).unlink(missing_ok=True)
    (VENV / "pyjhora_commit").unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="jyotish-engine-") as temp:
        source = Path(temp)
        run("git", "init", "-q", cwd=source)
        # A trusted local Git repository or bundle may preserve the pinned
        # object when the network source is unavailable. Never install the
        # user's working tree, branch HEAD, or a similarly named PyPI release.
        origin = PYJHORA_REPOSITORY
        if local_source is not None:
            origin = str(Path(local_source).expanduser().resolve(strict=True))
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            # A Git bundle may not support a shallow fetch.
            shallow = [] if local_source is not None else ["--depth", "1"]
            run("git", "fetch", "-q", *shallow, origin, PYJHORA_COMMIT, cwd=source, env=env)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(
                "Pinned PyJHora commit could not be fetched. Supply a trusted local Git repository "
                "or bundle containing the exact commit using --pyjhora-source; no version substitution.") from exc
        run("git", "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD", cwd=source)
        if run("git", "rev-parse", "HEAD", cwd=source, capture=True).strip() != PYJHORA_COMMIT:
            raise RuntimeError("The fetched PyJHora revision differs from the pinned revision.")
        # Use the actual filename and PEP 639 metadata accepted by modern setuptools.
        project = source / "pyproject.toml"
        config = project.read_text(encoding="utf-8")
        project.write_text(config.replace('readme = "README.MD"', 'readme = "README.md"')
                           .replace("license-expression =", "license ="), encoding="utf-8")
        run(PYTHON, "-m", "pip", "install", "--no-deps", "--no-build-isolation", "--force-reinstall", source)
        folder = Path(run(PYTHON, "-c", "import jhora; print(jhora.__path__[0])", capture=True).splitlines()[-1])
        ephemeris = folder / "data" / "ephe"
        ephemeris.mkdir(parents=True, exist_ok=True)
        # Also enforce SHA-256 digest verification on bundled ephemeris files.
        from engine.config import EPHEMERIS_SHA256
        import hashlib
        for filename, size in EPHEMERIS_FILES.items():
            asset = source / "src" / "jhora" / "data" / "ephe" / filename
            if asset.stat().st_size != size:
                raise RuntimeError(f"Unexpected ephemeris asset size: {filename}")
            expected_sha = EPHEMERIS_SHA256.get(filename)
            if expected_sha and hashlib.sha256(asset.read_bytes()).hexdigest() != expected_sha:
                raise RuntimeError(f"Unexpected ephemeris asset SHA-256 digest: {filename}")
            shutil.copyfile(asset, ephemeris / filename)
        swiss_module = Path(run(PYTHON, "-c", "import swisseph; print(swisseph.__file__)", capture=True).splitlines()[-1])
        write_manifest(VENV, source / "src" / "jhora", folder, swiss_module, PYJHORA_COMMIT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repair", action="store_true", help="Reinstall the engine and rerun checks")
    parser.add_argument("--compute-only", action="store_true", help="Install and test computation without the private reference corpus")
    parser.add_argument("--pyjhora-source", type=Path, help="Trusted local Git repository or bundle containing the exact pinned commit")
    args = parser.parse_args()
    if not (3, 11) <= sys.version_info[:2] <= (3, 13):
        raise RuntimeError("Use Python 3.11–3.13 with venv and pip available.")
    if not PYTHON.is_file():
        venv.EnvBuilder(with_pip=True).create(VENV)
    import json
    if not args.repair and args.pyjhora_source is None:
        status = subprocess.run([PYTHON, ROOT / "astro.py", "status"], capture_output=True, text=True)
        try:
            info = json.loads(status.stdout)
        except (ValueError, TypeError):
            info = {}
        if info.get("compute_ready"):
            if args.compute_only:
                run(PYTHON, ROOT / "engine" / "selftest.py", "--compute-only")
                return
            if not info.get("reference_index_ready"):
                run(PYTHON, ROOT / "astro.py", "refs", "index")
            run(PYTHON, ROOT / "engine" / "selftest.py")
            run(PYTHON, ROOT / "astro.py", "status")
            return
    run(PYTHON, "-m", "pip", "install", "--only-binary=:all:", "setuptools==80.9.0", "wheel==0.45.1")
    run(PYTHON, "-m", "pip", "install", "--only-binary=:all:", "-r", ROOT / "requirements.txt")
    install_swiss_binding()
    install_engine(args.pyjhora_source)
    run(PYTHON, "-m", "pip", "check")
    if args.compute_only:
        run(PYTHON, ROOT / "engine" / "selftest.py", "--compute-only")
    else:
        run(PYTHON, ROOT / "astro.py", "refs", "index")
        run(PYTHON, ROOT / "engine" / "selftest.py")
        run(PYTHON, ROOT / "astro.py", "status")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
