"""Connect the existing frozen-worker recovery fixture to real HA clicks."""
from pathlib import Path
import sys

from prepare_browser import replace_once


def prepare(repo, browser):
    fixture = repo / "tests/tools/test_n3w_t1_core_updater_ha_usb_r2.py"
    source = fixture.read_text()
    source = replace_once(source, 'CURRENT = "local/n3w-homeassistant:2026.10.0-aaaaaaaa"',
                          'CURRENT = "local/n3w-homeassistant:2026.10.0-0c73235a"')
    source = replace_once(source, 'TARGET = "local/n3w-homeassistant:2026.10.4-bbbbbbbb"',
                          'TARGET = "local/n3w-homeassistant:2026.10.4-5881590f"')
    start = source.index("def _exercise_target_import(")
    end = source.index("\ndef ", start + 1)
    function = source[start:end]
    function = replace_once(
        function,
        "def _exercise_target_import(tmp_path, monkeypatch, capsys, fault, *, single_image):",
        "def exercise_browser_rollback(tmp_path, monkeypatch, capsys, fault, *, single_image, browser):",
    )
    function = replace_once(function, '''    store = HaUsbStateStore(tmp_path / "state")
    runtime = ReleaseStartupRuntime(tmp_path / "application", None)
''', '''    store = HaUsbStateStore(browser.state)
    runtime = ReleaseStartupRuntime(tmp_path / "application", None)
    for name in ("manager", "broker"):
        reference, runtime_id = browser.peers[name]
        runtime.saved[name] = {"reference": reference, "runtime_id": runtime_id}
        runtime.running_ids[name] = runtime_id
        runtime.compose["services"][name]["image"] = reference
''')
    function = replace_once(function, 'production_worker = fault in {"install_worker", "install_worker_late_signature"}',
                            'production_worker = True')
    function = replace_once(function, '''        monkeypatch.setattr(socket, "create_connection", network_forbidden)
        monkeypatch.setattr(socket.socket, "connect", network_forbidden)
''', '')
    function = replace_once(function, '''        selected, signed_directory, release, _ = write_install_bundle(
            store.root, selected, signed_snapshot(),
            sha256_bytes(canonical(prepared["current_image_identity"])), make_signer(tmp_path),
            archive=target_path.read_bytes(),
        )
''', '''        compatibility = json.loads(
            (Path(os.environ["R902_REPO"]) / "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json").read_bytes()
        )["compatibility_evidence"]
        selected = replace(selected, compatibility_evidence={
            **selected.compatibility_evidence,
            **{field: compatibility[field] for field in ("predecessor_source_head", "target_source_head")},
        })
        selected, release = browser.stage_offer(
            tmp_path, selected, signed_snapshot(), sha256_bytes(canonical(prepared["current_image_identity"])),
            target_path.read_bytes(),
        )
''')
    function = replace_once(function, '''        raw_manifest = canonical({
            "schema": recovery_startup.APPROVED_MANIFEST_SCHEMA,
            "release_identity": release.pin.release_id, "target_archive_size_bytes": target.archive_size_bytes,
            "target": selected.public(),
        })
        endpoint = tmp_path / "ota.sock"
''', '''        raw_manifest = canonical({
            "schema": recovery_startup.APPROVED_MANIFEST_SCHEMA, "version": "2026.10.4",
            "approval_status": "APPROVED", "signature_status": "VERIFIED", "validity_status": "VALID",
            "verification_status": "PASS", "release_identity": release.pin.release_id,
            "target_archive_size_bytes": target.archive_size_bytes, "target": selected.public(),
        })
        from greenhouse_manager.runtime.t1_ota_manager import normalize_approved_manifest

        normalize_approved_manifest(json.loads(raw_manifest))
        endpoint = browser.manifest.with_name("worker.sock")
''')
    function = replace_once(function, '''        ipc = HaUsbIpcDispatcher(HaUsbIpcExecutor(
            store=store, admission_resolver=SimpleNamespace(resolve_homeassistant_release=lambda _: admission),
        ))
        monkeypatch.setattr(recovery_startup, "LocalApprovedHaRelease", lambda *_: SimpleNamespace(
            resolve_homeassistant_release=lambda _: admission,
        ))
        assert recovery_startup.cli(["--install-requested"]) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "NO_ADMITTED_INSTALL_REQUEST"
        def submit(action):
            return json.loads(ipc.handle(json.dumps({
                "schema": REQUEST_SCHEMA, "operation": "submit", "action": action,
                "target_release_id": admission.release_identity,
            }).encode()))

        assert submit("PREPARE")["accepted"] is True
''', '''        resolver = SimpleNamespace(resolve_homeassistant_release=lambda _: admission)
        monkeypatch.setattr(recovery_startup, "LocalApprovedHaRelease", lambda *_: resolver)
        browser.prepare(resolver)
''')
    function = replace_once(
        function, "f_bavail=usable, f_blocks=usable, f_bfree=usable, f_frsize=1,",
        "f_bavail=usable, f_blocks=usable, f_bfree=usable, f_frsize=1, f_fsid=filesystem_id,",
    )
    start = function.index('        customer_file = usb.root / "customer.txt"')
    end = function.index('        assert recovery_startup.cli(["--resume-pending"]) == 0\n', function.index(
        '        assert store.read()["phase"] == U3 and exports == [CURRENT, CURRENT]', start))
    function = function[:start] + '''        customer_file = usb.root / "customer.txt"
        customer_file.write_bytes(b"unrelated lab media data")
        assert runtime.issue_candidate_authority(store, "prepare", prepare_request) == "PREPARE_AUTHORITY_ISSUED"
        directory = usb.root / "N3W-OTA" / pending["transaction_id_sha256"]
''' + function[end:]
    end = function.index("    outcome = nullcontext()", start)
    start = function.index('        assert store.read()["phase"] == U4 and exports ==', start)
    function = function[:start] + '''        ready = store.read()
        assert ready["phase"] == U4 and not loads and runtime.starts == runtime.rewrites == 0
        assert (directory / "target.tar").read_bytes() == target_path.read_bytes()
        assert (directory / "predecessor.tar").read_bytes() == old_path.read_bytes()
        browser.install()
        requested = store.read()
        assert requested["phase"] == U5 and not requested["authorization_consumed"]
        request = {
            "binding_sha256": recovery_startup.requested_install_binding_sha256(requested),
            "authorization_id": AUTHORIZATION_ID, "expires_at_unix": 0x7FFFFFFF,
            "transaction_id_sha256": pending["transaction_id_sha256"],
        }
        assert runtime.issue_candidate_authority(store, "install", request) == "INSTALL_AUTHORITY_ISSUED"
        assert recovery_startup.cli(["--resume-pending"]) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "ROLLED_BACK"
        closed = store.read()
        assert closed["status"] == "ROLLED_BACK" and closed["phase"] == U13B
        assert closed["failure_code"] == "ha_usb_target_acceptance_proven_failure"
        assert closed["authorization_consumed"] and stops == [True]
        assert closed["transaction_id_sha256"] == pending["transaction_id_sha256"]
        assert loads == [TARGET, CURRENT] and target_starts == [U10]
        assert runtime.starts == runtime.rewrites == 2
        assert original_file.read_bytes() == b"original data"
        assert customer_file.read_bytes() == b"unrelated lab media data"
        assert HaProtectedDataEvidence(history, pairing).compare(closed["target_acceptance"]["data_sample"]) == "PASS"
        assert recovery_startup.cli(["--install-requested"]) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "NO_ADMITTED_INSTALL_REQUEST"
        assert store.read() == closed
        browser.terminal(closed, runtime)

''' + function[end:]
    function = function[:function.index("    outcome = nullcontext()")]
    (browser / "rollback_fixture.py").write_text(source + "\n\n" + function)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
