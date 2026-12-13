"""Copy what the agent App needs into app_deployment/, the App's source directory.

Run by the bundle build after `uv build` (databricks.yml), so the App gets only the package, its config and prompts,
not the notebooks and data. uv.lock is copied when present: it is not committed, so CI builds without it.
"""

from pathlib import Path
from shutil import copy2, copytree, ignore_patterns, rmtree

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "app_deployment"
FILES = ("pyproject.toml", "version.txt", "project_config.yml")
OPTIONAL_FILES = ("uv.lock",)
DIRECTORIES = ("src", "prompts")


def main() -> None:
    """Replace the snapshot's files and directories with the current ones."""
    DESTINATION.mkdir(exist_ok=True)
    for name in FILES:
        copy2(ROOT / name, DESTINATION / name)
    for name in OPTIONAL_FILES:
        if (ROOT / name).exists():
            copy2(ROOT / name, DESTINATION / name)
        else:
            (DESTINATION / name).unlink(missing_ok=True)
    for name in DIRECTORIES:
        rmtree(DESTINATION / name, ignore_errors=True)
        copytree(ROOT / name, DESTINATION / name, ignore=ignore_patterns("__pycache__", "*.pyc", "*.egg-info"))


if __name__ == "__main__":
    main()
