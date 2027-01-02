"""Offline regressions for a clean, one-shot Golden Images demo build."""
import unittest
from pathlib import Path

PACKER = Path(__file__).resolve().parents[1] / "packer"

APT_SCRIPTS = [
    "01-base-packages.sh", "02-docker-install.sh", "03-kvm-specific.sh",
    "20-lb-packages.sh", "21-observer-packages.sh",
    "22-tunnel-packages.sh", "99-cleanup-sanitize.sh",
]


class GoldenBuildTests(unittest.TestCase):
    def test_all_packer_apt_operations_use_bounded_lock_wait(self):
        for name in APT_SCRIPTS:
            with self.subTest(name=name):
                content = (PACKER / "scripts" / name).read_text()
                lines = [line.strip() for line in content.splitlines()
                         if line.lstrip().startswith("apt-get ")]
                self.assertTrue(lines, f"No apt-get commands found: {name}")
                for line in lines:
                    self.assertRegex(
                        line, r"^apt-get -o DPkg::Lock::Timeout=600 "
                    )

    def test_sanitize_does_not_delete_dpkg_lock_or_kill_apt(self):
        content = (PACKER / "scripts" / "99-cleanup-sanitize.sh").read_text()
        self.assertIn("apt-daily.timer apt-daily-upgrade.timer", content)
        self.assertNotIn("rm -f /var/lib/dpkg/lock", content)
        self.assertNotIn("killall apt", content)

    def test_db_builder_quiesces_apt_timers_inside_disposable_clone(self):
        content = (PACKER / "db-kvm.pkr.hcl").read_text()
        self.assertIn("systemctl stop apt-daily.timer apt-daily-upgrade.timer", content)
        self.assertIn("/99-cleanup-sanitize.sh", content)


if __name__ == "__main__":
    unittest.main()
