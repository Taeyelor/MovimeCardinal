import os
from pathlib import Path


def media_root():
    return Path(os.environ.get("CARDINAL_MEDIA_DIR", "var/media")).resolve()


def download_root():
    return media_root() / "downloads"


def episode_download_dir(episode_id):
    return download_root() / str(episode_id)
