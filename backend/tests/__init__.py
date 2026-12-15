"""Backend tests.

Every test runs against the committed example profile in `examples/cv/` (a made-up
person), never against the user's own `cv/` folder. Set before any app module reads
its settings.
"""

import os
from pathlib import Path

os.environ["JOBPILOT_CV_DIR"] = str(Path(__file__).resolve().parents[2] / "examples" / "cv")
