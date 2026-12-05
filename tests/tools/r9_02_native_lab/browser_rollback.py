"""Use HA controls to drive the frozen host rollback against isolated fixtures."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

from playwright.sync_api import expect

from rollback_fixture import exercise_browser_rollback
from test_n3w_t1_core_updater_release_contract import write_install_bundle


class OutputCapture:
    def __init__(self):
        self.stream = io.StringIO()

    def readouterr(self):
        output = self.stream.getvalue()
        self.stream.seek(0)
        self.stream.truncate(0)
        return SimpleNamespace(out=output)


def verify_host_rollback(work, host, store, executor, page, patch, observations, media_present,
                         click_button, close_dialog, until, page_result, signer):
    ledger = store.path.read_bytes()
    registrations = host.registrations()
    peers = {name: (host.bindings[name], host.image_ids[host.bindings[name]]) for name in ("manager", "broker")}
    state = store.root
    signed_root = state / "signed-releases"
    accepted_file = signed_root / "accepted-release.json"
    accepted = accepted_file.read_bytes()
    predecessor = json.loads(accepted)
    assert predecessor["components"]["manager"]["image"] == peers["manager"][0]

    def stage_offer(tmp_path, target, snapshot, baseline_sha, payload):
        target, staged, release, _ = write_install_bundle(
            tmp_path / "publisher", target, snapshot, baseline_sha, signer, archive=payload,
            predecessor=predecessor, stack_version="1.0.2",
        )
        assert (staged.parent / "trust.json").read_bytes() == (signed_root / "trust.json").read_bytes()
        shutil.copytree(staged, signed_root / "homeassistant")
        return target, release
    scratch = Path(work) / "full-host-rollback"
    scratch.mkdir(mode=0o700)
    manifest = Path(work) / "approved-homeassistant.json"

    lab_stdout = sys.stdout

    def prepare(resolver):
        patch.setattr(executor, "admission_resolver", resolver)
        button = page.get_by_text("准备 Home Assistant 升级", exact=False).first
        expect(button).to_be_visible(timeout=30000)
        with redirect_stdout(lab_stdout):
            click_button(page, button)
        until(lambda: len(observations) == 2)
        assert observations[-1]["request"]["action"] == "PREPARE" and observations[-1]["accepted"]
        close_dialog(page)
        media_present[0] = True

    def install():
        expect(page.get_by_text("准备完成，等待安装", exact=False).first).to_be_visible(timeout=30000)
        page.get_by_text("Home Assistant", exact=True).last.click()
        expect(page.get_by_text("请保持供电和 U 盘连接", exact=False).first).to_be_visible(timeout=15000)
        page.get_by_role("button", name="Update", exact=True).last.click(timeout=10000)
        until(lambda: len(observations) == 3)
        assert observations[-1]["request"]["action"] == "INSTALL" and observations[-1]["accepted"]
        close_dialog(page)

    outcome = {}

    def terminal(closed, runtime):
        expected = "升级失败，已恢复升级前的版本"
        expect(page.get_by_text(expected, exact=False).first).to_be_visible(timeout=30000)
        assert expected in page_result()[1]
        assert runtime.render_compose()["services"]["manager"]["image"] == peers["manager"][0]
        assert runtime.render_compose()["services"]["broker"]["image"] == peers["broker"][0]
        outcome.update(
            event="frozen_host_ha_rollback", status=closed["status"], phase=closed["phase"],
            cause=closed["failure_code"], browser_status=expected,
            ha_transaction=closed["transaction_id_sha256"], restore_step=closed["ha_data_restore"]["step"],
            authorization_consumed=closed["authorization_consumed"], worker_boundary="isolated host fixture",
        )

    control = SimpleNamespace(state=state, manifest=manifest, peers=peers, prepare=prepare,
                              install=install, terminal=terminal, stage_offer=stage_offer)
    capture = OutputCapture()
    with patch.context() as worker_patch, redirect_stdout(capture.stream):
        exercise_browser_rollback(scratch, worker_patch, capture, "accept_failed", single_image=True, browser=control)
    assert store.path.read_bytes() == ledger and accepted_file.read_bytes() == accepted
    assert host.registrations() == registrations
    host.check_peers_after_host_lab(peers)
    outcome["manager_ledger_preserved"] = True
    outcome["manager_registrations_preserved"] = True
    outcome["native_peers_preserved"] = True
    outcome["accepted_manager_release_preserved"] = True
    print(json.dumps(outcome, ensure_ascii=False, sort_keys=True), flush=True)
