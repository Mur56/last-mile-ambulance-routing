"""Download and verify the pinned participant-free local ASR artifact."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from huggingface_hub import snapshot_download

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK = ROOT / "config" / "models" / "faster-whisper-small.json"
DEFAULT_TARGET = ROOT / ".runtime" / "models" / "faster-whisper"
ALLOWED_MODEL_ROOT = (ROOT / ".runtime" / "models").resolve()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_lock(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema_version") != 1:
        raise RuntimeError("unsupported ASR model-lock schema")
    return value


def verify(target: Path, lock: dict[str, Any]) -> dict[str, str]:
    observed: dict[str, str] = {}
    for relative_name, requirement in lock["files"].items():
        path = target / relative_name
        if requirement.get("required") and not path.is_file():
            raise RuntimeError(f"required ASR artifact is missing: {relative_name}")
        if not path.is_file():
            continue
        observed[relative_name] = sha256_file(path)
        expected = requirement.get("sha256")
        if expected and observed[relative_name] != expected:
            raise RuntimeError(f"ASR artifact hash mismatch: {relative_name}")
    return observed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()

    lock = load_lock(args.lock.resolve())
    target = args.target.resolve()
    if target == ALLOWED_MODEL_ROOT or not target.is_relative_to(ALLOWED_MODEL_ROOT):
        raise RuntimeError("ASR target must be a child of .runtime/models")
    if args.verify_only:
        observed = verify(target, lock)
        reused = True
    else:
        if target.exists() and not args.replace:
            # A complete existing artifact is a successful idempotent setup.
            observed = verify(target, lock)
            reused = True
        else:
            partial = target.with_name(f"{target.name}.partial")
            if partial.exists():
                shutil.rmtree(partial)
            partial.parent.mkdir(parents=True, exist_ok=True)
            snapshot_download(
                repo_id=lock["model_id"],
                revision=lock["revision"],
                local_dir=partial,
                allow_patterns=list(lock["files"]),
            )
            observed = verify(partial, lock)
            if target.exists():
                shutil.rmtree(target)
            partial.replace(target)
            reused = False

    manifest = {
        "schema_version": 1,
        "model_id": lock["model_id"],
        "revision": lock["revision"],
        "license_spdx": lock["license_spdx"],
        "files": observed,
        "network_download_at_runtime": False,
    }
    manifest_path = target / "installed-model-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {"ok": True, "target": str(target), "reused": reused, **manifest},
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
