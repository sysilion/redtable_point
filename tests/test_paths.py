import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _path(cwd, folder, expression, **env):
    clean = {k: v for k, v in os.environ.items() if k not in ("GOODS_TOOLS_DIR", "COLLECTOR_OUTPUT_DIR")}
    code = f"import sys; sys.path.insert(0, {str(ROOT / folder)!r}); {expression}"
    return subprocess.run(
        [sys.executable, "-c", code], cwd=cwd, env={**clean, **env},
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def test_collectors_and_consolidate_share_the_default_folder(tmp_path):
    out = _path(tmp_path, "collectors", "import common; print(common.OUTPUT_DIR)")
    src = _path(tmp_path, "scripts", "import consolidate; print(consolidate.GOODS_TOOLS_DIR)")
    assert out == src == str(ROOT)


def test_environment_overrides_still_win(tmp_path):
    out = _path(tmp_path, "collectors", "import common; print(common.OUTPUT_DIR)",
                COLLECTOR_OUTPUT_DIR="/x")
    src = _path(tmp_path, "scripts", "import consolidate; print(consolidate.GOODS_TOOLS_DIR)",
                GOODS_TOOLS_DIR=".")
    assert (out, src) == ("/x", ".")
