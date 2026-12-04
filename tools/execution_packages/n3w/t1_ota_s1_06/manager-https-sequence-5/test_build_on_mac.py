import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace

import build_on_mac
from n3w_t1_core_updater_ha_ipc import read_local_release_input


def test_signer_uses_canonical_paths_below_symlinked_temp_directory(tmp_path, monkeypatch):
    real_temp = tmp_path.resolve() / "private-var"
    real_temp.mkdir()
    temp_alias = tmp_path / "var"
    temp_alias.symlink_to(real_temp, target_is_directory=True)
    monkeypatch.setattr(tempfile, "tempdir", str(temp_alias))

    signer = tmp_path / "signer"
    signer.mkdir()
    public = bytes.fromhex("302a300506032b6570032100") + bytes(range(32))
    (signer / "signer-public.der").write_bytes(public)
    monkeypatch.setattr(build_on_mac, "SIGNER_SHA256", hashlib.sha256(public).hexdigest())
    monkeypatch.setattr(build_on_mac.subprocess, "check_output", lambda *a, **kw: "OpenSSL 3.5.7\n")
    monkeypatch.setattr(build_on_mac, "verified_tar", lambda archive, manifest, stage: stage / "manager.tar")
    monkeypatch.setattr(build_on_mac, "isolated_builder", lambda stage, openssl: stage / "builder.py")
    checked = []

    def inspect_inputs(command, *, check):
        trust = Path(command[command.index("--trust-policy") + 1])
        candidate = Path(command[command.index("--candidate") + 1])
        for path in (trust, candidate / "release.json"):
            assert read_local_release_input(path, limit=16384, private=False)
            checked.append(path)

    monkeypatch.setattr(build_on_mac.subprocess, "run", inspect_inputs)
    build_on_mac.build(SimpleNamespace(
        openssl=Path(__file__), signer=signer, artifact=tmp_path / "artifact.zip", output=tmp_path / "channel",
    ))
    assert len(checked) == 2
    assert all(path.is_relative_to(real_temp) for path in checked)
