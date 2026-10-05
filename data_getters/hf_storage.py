"""Upload and download project data from the Hugging Face dataset repo.

All getter output now lives in the dataset repository
``NotASI/HKO-EVALUATOR-DATA`` instead of the GitHub repo. Getters keep writing
local Parquet files exactly as before; this module is the single place that
moves those files to and from the Hub.

Environment overrides
---------------------
- ``HF_REPO_ID``   target repo (default ``NotASI/HKO-EVALUATOR-DATA``). Point a
                   test run at a scratch repo, e.g.
                   ``HF_REPO_ID=NotASI/HKO-EVALUATOR-DATA-TEST``.
- ``HF_REPO_TYPE`` ``dataset`` (default), ``model`` or ``space``.
- ``HF_TOKEN``     token to authenticate with; ``huggingface_hub`` reads it
                   automatically. In CI the workflow sets it from the OIDC
                   exchange, falling back to the ``HF_TOKEN`` secret.

Authentication
--------------
- Reading is anonymous: the dataset is public, so ``snapshot``/``fetch_file``
  need no token.
- Uploading needs write access. Locally, run ``hf auth login`` once (a user
  token with write access to the repo), or set ``HF_TOKEN``.
- In CI (GitHub Actions): the workflow exchanges its OIDC token for a
  short-lived, repo-scoped write token via the trusted publisher, and falls
  back to the ``HF_TOKEN`` secret when OIDC is unavailable. See
  ``.github/workflows/``.

CLI
---
    # Upload a file or a whole directory (never deletes remote files).
    python data_getters/hf_storage.py upload HKO_currents
    python data_getters/hf_storage.py upload OM_data/OM_2024.parquet

    # Mirror the whole dataset (or a subset) to a local directory.
    python data_getters/hf_storage.py snapshot --local-dir data
    python data_getters/hf_storage.py snapshot --include "HKO_Stations_Data/*/*.parquet"

    # Fetch one file and print its cached local path.
    python data_getters/hf_storage.py fetch OM_data/OM_2024.parquet
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download, snapshot_download

# Defaults for the public dataset repo that is the single home for all project
# data. Override at runtime with HF_REPO_ID / HF_REPO_TYPE (e.g. to point a test
# run at a scratch repo).
DEFAULT_REPO_ID = "NotASI/HKO-EVALUATOR-DATA"
DEFAULT_REPO_TYPE = "dataset"

# Backwards-compatible aliases for the defaults.
REPO_ID = DEFAULT_REPO_ID
REPO_TYPE = DEFAULT_REPO_TYPE

# Project root (parent of data_getters/), used to derive repo paths.
ROOT = Path(__file__).resolve().parent.parent


def repo_id() -> str:
    """Dataset repo to use, honouring the ``HF_REPO_ID`` override."""
    return os.environ.get("HF_REPO_ID") or DEFAULT_REPO_ID


def repo_type() -> str:
    """Repo type to use, honouring the ``HF_REPO_TYPE`` override."""
    return os.environ.get("HF_REPO_TYPE") or DEFAULT_REPO_TYPE


def default_repo_path(local_path: Path) -> str:
    """Return the path *local_path* should live at inside the HF repo.

    Paths inside this repository keep their repo-relative location, so
    ``HKO_currents/<run>/HKO.parquet`` stays under ``HKO_currents/`` on the
    Hub. Paths outside the repo fall back to their basename.
    """
    try:
        return local_path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return local_path.name


def upload(
    local_path: str | Path,
    repo_path: str | None = None,
    message: str | None = None,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
):
    """Upload one file or directory to the dataset repo.

    Directories are uploaded with ``upload_folder`` and files with
    ``upload_file``. Remote files are only added or overwritten - nothing on the
    Hub is deleted, so appending timestamped runs is safe.

    *repo_path* defaults to the path relative to the project root (see
    ``default_repo_path``).
    """
    api = HfApi()

    local_path = Path(local_path).expanduser()
    if not local_path.exists():
        raise FileNotFoundError(f"No such file or directory: {local_path}")

    target = repo_path or default_repo_path(local_path)
    commit_message = message or f"Upload {target}"

    if local_path.is_dir():
        # A run that fetched nothing still leaves an empty directory behind;
        # skip it instead of creating an empty commit.
        if not any(child.is_file() for child in local_path.rglob("*")):
            print(f"No files to upload under {local_path}; skipping.")
            return None
        return api.upload_folder(
            repo_id=repo_id(),
            repo_type=repo_type(),
            folder_path=str(local_path),
            path_in_repo=target,
            allow_patterns=include,
            ignore_patterns=exclude,
            commit_message=commit_message,
        )

    return api.upload_file(
        repo_id=repo_id(),
        repo_type=repo_type(),
        path_or_fileobj=str(local_path),
        path_in_repo=target,
        commit_message=commit_message,
    )


def snapshot(
    local_dir: str | Path = "data",
    include: list[str] | None = None,
    exclude: list[str] | None = None,
) -> Path:
    """Mirror the dataset (or a subset) into *local_dir* and return the path.

    Uses ``snapshot_download`` with ``local_dir``, so only new or changed files
    are transferred on repeat calls.
    """
    path = snapshot_download(
        repo_id=repo_id(),
        repo_type=repo_type(),
        local_dir=str(local_dir),
        allow_patterns=include,
        ignore_patterns=exclude,
    )
    return Path(path)


def fetch_file(repo_path: str) -> Path:
    """Download one file to the HF cache and return its local path.

    The returned path can be passed straight to ``pd.read_parquet``.
    """
    return Path(
        hf_hub_download(repo_id=repo_id(), filename=repo_path, repo_type=repo_type())
    )


def _add_pattern_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--include",
        action="append",
        default=None,
        metavar="GLOB",
        help="Only upload/download paths matching this glob (repeatable).",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=None,
        metavar="GLOB",
        help="Skip paths matching this glob (repeatable).",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=f"Upload/download project data on {repo_id()}.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    upload_parser = sub.add_parser("upload", help="Upload a file or directory.")
    upload_parser.add_argument("local_path", help="Local file or directory to upload.")
    upload_parser.add_argument(
        "--repo-path",
        default=None,
        help="Destination path in the repo (default: repo-relative local path).",
    )
    upload_parser.add_argument("--message", default=None, help="Commit message.")
    _add_pattern_flags(upload_parser)

    snapshot_parser = sub.add_parser(
        "snapshot", help="Mirror the dataset to a local directory."
    )
    snapshot_parser.add_argument(
        "--local-dir", default="data", help="Directory to download into (default: data)."
    )
    _add_pattern_flags(snapshot_parser)

    fetch_parser = sub.add_parser(
        "fetch", help="Download one file and print its local path."
    )
    fetch_parser.add_argument("repo_path", help="Path of the file inside the repo.")

    args = parser.parse_args()

    if args.command == "upload":
        info = upload(
            args.local_path,
            repo_path=args.repo_path,
            message=args.message,
            include=args.include,
            exclude=args.exclude,
        )
        if info is not None:
            print(f"Uploaded {args.local_path} -> {repo_id()}")
            print(info)
    elif args.command == "snapshot":
        path = snapshot(
            local_dir=args.local_dir, include=args.include, exclude=args.exclude
        )
        print(path)
    elif args.command == "fetch":
        print(fetch_file(args.repo_path))


if __name__ == "__main__":
    main()
