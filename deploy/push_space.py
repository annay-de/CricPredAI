"""Upload the repository to the Hugging Face Space named in HF_SPACE.

Large and binary files go up through the Hub's own storage, so the Space
needs no git LFS setup. Files the site does not need stay behind."""

from __future__ import annotations

import os
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent
IGNORE = [
    ".git/*", ".github/*", "**/__pycache__/*", "*.pyc", "work/*", "outputs/*", "grading_feedback/*",
    "artifacts/cache/*", "Data/world_dataset.csv", "Data/ipl_cricsheet.csv", "Data/IPL_snapshot.csv",
    "README.md", "deploy/*", ".streamlit/*",
]


def main() -> None:
    space = os.environ["HF_SPACE"]
    api = HfApi(token=os.environ["HF_TOKEN"])
    api.create_repo(space, repo_type="space", space_sdk="docker", exist_ok=True)
    api.upload_folder(
        repo_id=space, repo_type="space", folder_path=str(ROOT), ignore_patterns=IGNORE,
        delete_patterns=["*", "!README.md"], commit_message="Sync from GitHub",
    )
    api.upload_file(
        repo_id=space, repo_type="space", path_or_fileobj=str(ROOT / "deploy" / "space-README.md"),
        path_in_repo="README.md", commit_message="Space card",
    )
    print(f"Uploaded to https://huggingface.co/spaces/{space}")


if __name__ == "__main__":
    main()
