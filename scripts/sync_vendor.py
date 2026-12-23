"""Copy the `ragdocs` package from project 1 into vendor/, recording the commit it came from.

    python scripts/sync_vendor.py                     # from ../rag-chat-docs
    python scripts/sync_vendor.py path/to/rag-chat-docs

Vendoring keeps this repo runnable on its own. Don't edit vendor/ by hand: fix project 1 and re-sync.
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "rag-chat-docs"
    if not (src / "ragdocs" / "__init__.py").exists():
        sys.exit(f"No ragdocs package in {src}")
    git = subprocess.run(["git", "-C", str(src), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    commit = git.stdout.strip() if git.returncode == 0 else "unknown"
    dest = ROOT / "vendor" / "ragdocs"
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(src / "ragdocs", dest, ignore=shutil.ignore_patterns("__pycache__"))
    (ROOT / "vendor" / "RAGDOCS_VERSION").write_text(f"rag-chat-docs {commit}\n", encoding="utf-8")
    print(f"vendored ragdocs at {commit}")


if __name__ == "__main__":
    main()
