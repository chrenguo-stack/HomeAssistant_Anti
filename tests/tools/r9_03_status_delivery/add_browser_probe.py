"""Assert the site-configured link in the real HA device view before the upgrade."""
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
setup = """        candidate_path, _, _ = _approved_release(work, ha_store)"""
probe = '            device_page(page)\n            evidence(event="device",'
replacement = '''            device_page(page)
            url = "https://192.0.2.201:18443/"
            expect(page.locator(f'a[href="{url}"]').first).to_be_visible(timeout=25000)
            evidence(event="status_link_before_upgrade", observed=True)
            evidence(event="device",'''
assert source.count(setup) == 1
assert source.count(probe) == 1
source = source.replace(setup, '''        supplied_url = work / "public-url"
        supplied_url.write_text("https://192.0.2.201:18443/\\n")
        subprocess.run(["sudo", "install", "-o", "root", "-g", "root", "-m", "0644",
                        str(supplied_url), str(work / "status-url")], check=True)
''' + setup)
source = source.replace(probe, replacement)
path.write_text(source)
