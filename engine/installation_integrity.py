"""Local installation integrity attestation (not a cryptographic publisher signature).

Setup compares installed Python modules with the verified Git checkout before
recording their hashes. Runtime checks those hashes, the native Swiss binding,
and separately the pinned ephemeris assets. A legacy text marker is not proof.
"""
from pathlib import Path
import hashlib
import json
import os
import tempfile


MANIFEST_NAME = "pyjhora_installation.json"


def file_digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def python_inventory(root):
    root = Path(root)
    return {p.relative_to(root).as_posix(): file_digest(p)
            for p in sorted(root.rglob("*.py")) if p.is_file()}


def write_manifest(prefix, source_root, installed_root, swiss_module, commit):
    expected = python_inventory(source_root)
    actual = python_inventory(installed_root)
    if not expected or expected != actual:
        differing = sorted(k for k in expected.keys() | actual.keys()
                           if expected.get(k) != actual.get(k))
        raise RuntimeError(f"Installed PyJHora differs from pinned checkout: {differing[:12]}")
    record = {"schema_version": 1, "commit": commit, "python_files": expected,
              "swiss_module_sha256": file_digest(swiss_module)}
    path = Path(prefix) / MANIFEST_NAME
    fd, tmp = tempfile.mkstemp(prefix=".installation-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, sort_keys=True, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return record


def verify_manifest(prefix, installed_root, swiss_module, expected_commit):
    try:
        record = json.loads((Path(prefix) / MANIFEST_NAME).read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("schema_version") != 1:
            return {"verified": False, "commit": None, "error": "invalid installation manifest"}
        commit = record.get("commit")
        if commit != expected_commit:
            return {"verified": False, "commit": commit, "error": "installation commit differs from pin"}
        expected = record.get("python_files")
        if not isinstance(expected, dict) or not expected or not installed_root:
            return {"verified": False, "commit": commit, "error": "missing Python source inventory"}
        actual = python_inventory(installed_root)
        changed = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
        swiss_ok = bool(swiss_module and file_digest(swiss_module) == record.get("swiss_module_sha256"))
        return {"verified": not changed and swiss_ok, "commit": commit,
                "python_file_count": len(actual), "changed_python_files": changed,
                "swiss_module_verified": swiss_ok,
                "error": None if not changed and swiss_ok else "installed source or Swiss binding changed"}
    except (OSError, ValueError, TypeError) as exc:
        return {"verified": False, "commit": None, "error": str(exc)}


def runtime_failures(info):
    failures = []
    if info.get("revision_matches_baseline") is not True:
        failures.append("pinned source installation not verified")
    if info.get("distribution_version") != info.get("distribution_version_expected"):
        failures.append("PyJHora distribution version mismatch")
    if not info.get("runtime_version"):
        failures.append("PyJHora runtime version unavailable")
    if info.get("swiss_ephemeris_version") != info.get("swiss_ephemeris_expected"):
        failures.append("Swiss binding version mismatch")
    assets = info.get("ephemeris_ok") or {}
    if not assets or not all(assets.values()):
        failures.append("pinned ephemeris assets missing or modified")
    return failures
