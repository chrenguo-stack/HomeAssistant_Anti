"""Pin the build context's existing Python base for the isolated R9 candidate."""
import os
from pathlib import Path
import sys

dockerfile = Path(sys.argv[1])
source = dockerfile.read_text()
base = "FROM python:3.11-slim AS runtime\n"
assert source.startswith(base)
dockerfile.write_text(source.replace(base, f"FROM {os.environ['BASE_IMAGE']} AS runtime\n", 1))
