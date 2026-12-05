"""Apply the narrow native-runtime overlay to the archived browser fixture."""
from pathlib import Path
import shutil
import sys


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"fixture anchor changed: {before.splitlines()[0]}")
    return source.replace(before, after, 1)


def prepare(repo, destination):
    archive = repo / "docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-02"
    destination.mkdir(parents=True)
    for name in ("ha_browser.py", "manager.py"):
        shutil.copyfile(archive / name, destination / name)
    shutil.copyfile(Path(__file__).with_name("native_manager_host.py"), destination / "native_manager_host.py")
    source = (archive / "browser_ota.py").read_text()
    source = replace_once(
        source, "from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge",
        "from native_manager_host import NativeManagerHost\nfrom greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge",
    )
    source = replace_once(source, '''            host = FakeHost()
            host.image_storage_available_bytes = lambda: 512 * 1024 * 1024
            before = baseline()
            proposal = target("manager", sha256(image_archive(NEW["manager"])).hexdigest())
''', '''            host = NativeManagerHost(work / "business-state")
            host.image_storage_available_bytes = lambda: 512 * 1024 * 1024
            before, proposal, archive = host.configure_target(Path(os.environ["R902_FROZEN_MANAGER_DIR"]))
''')
    source = replace_once(
        source,
        "            prepare_offer(work, store, host, before, proposal, patch)",
        "            prepare_offer(work, store, host, before, proposal, patch, archive=archive)",
    )
    source = replace_once(source, "def prepare_offer(work, store, host, before, proposal, patch):",
                          "def prepare_offer(work, store, host, before, proposal, patch, *, archive):")
    source = replace_once(
        source, '        work / "publisher", proposal, host.inspect_v2(), canonical_sha256(before.public()), make_signer(work),',
        '        work / "publisher", proposal, host.inspect_v2(), canonical_sha256(before.public()), make_signer(work),\n'
        '        archive=archive,',
    )
    source = replace_once(source, '                elif scenario == "unknown_outcome":', '''                elif scenario == "native_manager":
                    assert startup.main(pending_only=True) == 0
                    close_dialog(page)
                    expect(page.get_by_text("Manager 升级成功", exact=False).first).to_be_visible(timeout=30000)
                    assert store.read()["status"] == "COMMITTED"
                    assert host.events.count("rewrite:manager") == host.events.count("quiesce:manager") == 1
                    host.check_committed_business()
                    evidence(event="native_manager_committed", old=host.image_ids[before.stack_images["manager"]],
                             new=host.image_ids[proposal.target_image_ref], peers_unchanged=True,
                             old_registration_preserved=True, new_registration_written=True)
                    failed, restored = host.check_failed_ha_candidate(store.path)
                    evidence(event="native_followup_ha_failure_returned", failed_image_id=failed,
                             restored_image_id=restored, manager_commit_retained=True,
                             new_registration_preserved=True, trigger="isolated Docker fixture")
                elif scenario == "unknown_outcome":''')
    source = replace_once(source, 'executable_path="/usr/bin/chromium"',
                          'executable_path=os.environ["R902_CHROMIUM"]')
    if "--host-rollback" in sys.argv:
        source = replace_once(
            source,
            "            prepare_offer(work, store, host, before, proposal, patch, archive=archive)",
            "            lab_signer = prepare_offer(work, store, host, before, proposal, patch, archive=archive)",
        )
        source = replace_once(
            source,
            "    proposal, published, release, _ = write_install_bundle(\n"
            '        work / "publisher", proposal, host.inspect_v2(), canonical_sha256(before.public()), make_signer(work),',
            "    signer = make_signer(work)\n"
            "    proposal, published, release, _ = write_install_bundle(\n"
            '        work / "publisher", proposal, host.inspect_v2(), canonical_sha256(before.public()), signer,',
        )
        source = replace_once(
            source, '    assert not (store.root / "product-user-intent.json").exists()',
            '    assert not (store.root / "product-user-intent.json").exists()\n    return signer',
        )
        from prepare_rollback import prepare as prepare_rollback

        prepare_rollback(repo, destination)
        shutil.copyfile(Path(__file__).with_name("browser_rollback.py"), destination / "browser_rollback.py")
        source = replace_once(
            source, "from native_manager_host import NativeManagerHost",
            "from native_manager_host import NativeManagerHost\nfrom browser_rollback import verify_host_rollback",
        )
        source = replace_once(
            source, '        executor = HaUsbIpcExecutor(store=ha_store, admission_resolver=resolver)',
            '        patch.setattr("n3w_t1_core_updater_ha_ipc.observe_bound_usb_mounts",\n'
            '                      lambda *_: ("OBSERVED", "MOUNT_SEEN") if media_present[0] else ("NOT_OBSERVED", "UNKNOWN"))\n'
            '        executor = HaUsbIpcExecutor(store=ha_store, admission_resolver=resolver)',
        )
        source = replace_once(source, '''                    failed, restored = host.check_failed_ha_candidate(store.path)
                    evidence(event="native_followup_ha_failure_returned", failed_image_id=failed,
                             restored_image_id=restored, manager_commit_retained=True,
                             new_registration_preserved=True, trigger="isolated Docker fixture")''',
                              '''                    verify_host_rollback(
                        work, host, store, executor, page, patch, ipc_observations, media_present,
                        click_button, close_dialog, until, page_result, lab_signer,
                    )''')
    (destination / "browser_ota.py").write_text(source)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
