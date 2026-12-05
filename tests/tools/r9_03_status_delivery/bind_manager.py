"""Record the image, source and archive identities independently."""
import hashlib
import json
import os
from pathlib import Path
import sys

root = Path(sys.argv[1])
image = json.loads(Path(sys.argv[2]).read_text())[0]
assert image["Architecture"] == "arm64"
assert image["Os"] == "linux"
assert image["Config"]["User"] == "greenhouse"
assert image["Config"]["Entrypoint"] == ["greenhouse-manager"]
archive = root / "manager-arm64.tar"
with archive.open("rb") as stream:
    archive_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
record = {
    "purpose": "R9-03 isolated source candidate",
    "source_head": os.environ["CANDIDATE_SOURCE"],
    "source_tree": os.environ["CANDIDATE_TREE"],
    "manager_subtree": os.environ["CANDIDATE_MANAGER_TREE"],
    "base_image": os.environ["BASE_IMAGE"],
    "manager_image": os.environ["CANDIDATE_TAG"],
    "config_id": image["Id"],
    "archive_sha256": archive_sha256,
    "archive_bytes": archive.stat().st_size,
    "platform": "linux/arm64",
}
(root / "binding.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
print(json.dumps(record, sort_keys=True))
