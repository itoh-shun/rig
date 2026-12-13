#!/usr/bin/env python3
"""Entry point for hooks/enforce-response-language.sh.

Run by path with `python3 -I`, never with `-m`: `-m` puts the session's working directory
(the project the user opened) at the front of sys.path, so a repository that ships its own
`rig_workbench/` package would have it imported and executed by this hook. `-I` keeps the
working directory and PYTHON* variables out; the repository root is added explicitly below.
"""

import pathlib
import sys

_REPO_ROOT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, _REPO_ROOT)

from rig_workbench.console import harden_streams  # noqa: E402
from rig_workbench.response_language import main  # noqa: E402

if __name__ == "__main__":
    harden_streams()
    raise SystemExit(main())
