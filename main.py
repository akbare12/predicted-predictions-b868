"""Sandbox entrypoint: copy the bind receipt to the output directory.

The live bot is bot.py and runs outside the sandbox. This file only
hands PREDICTED.json to the grader, byte for byte.
"""

import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", str(here)))
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    src = bot_dir / "PREDICTED.json"
    if not src.exists():
        src = here / "PREDICTED.json"
    if not src.exists():
        print(f"PREDICTED.json not found in {bot_dir} or {here}", file=sys.stderr)
        return 1
    try:
        shutil.copyfile(src, out_dir / "PREDICTED.json")
    except OSError as exc:
        print(f"copy failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
