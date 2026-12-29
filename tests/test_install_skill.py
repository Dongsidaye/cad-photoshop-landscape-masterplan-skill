"""Offline checks for the two workspace layouts and installation safeguards."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import install_skill as skill


class WorkspaceInstall(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "庭院 study"
        self.project.mkdir()
        self.shared = self.project / ".agents/skills" / skill.NAME
        self.claude = self.project / ".claude/skills" / skill.NAME

    def install(self, agent="all", check=False):
        with redirect_stdout(StringIO()):
            skill.install(self.project, agent, check)

    def test_standalone_packages_and_repeat(self):
        self.install()
        for folder in (self.shared, self.claude):
            self.assertIn("name: " + folder.name + "\n", (folder / "SKILL.md").read_text("utf8"))
            for key in ("workflow_v3/workflow.py", "scripts/run_pipeline.py", "docs/demo_court.py",
                        "assets/landscape.png", "references/a1-workflow.md"):
                self.assertTrue((folder / key).is_file())
            subprocess.run([sys.executable, "-B", str(folder / "scripts/install_skill.py"),
                            "--workspace", str(self.project), "--check"], cwd=self.project,
                           check=True, capture_output=True)
        old = (self.shared / "SKILL.md").stat().st_mtime_ns
        self.install()
        self.assertEqual(old, (self.shared / "SKILL.md").stat().st_mtime_ns)
        self.assertEqual(len(list(self.project.rglob("SKILL.md"))), 2)

    def test_check_only_and_agent_locations(self):
        with self.assertRaises(FileNotFoundError):
            self.install(check=True)
        self.assertFalse(list(self.project.iterdir()))
        self.install("codex")
        for agent in ("antigravity", "openclaw"):
            self.install(agent, check=True)
        self.assertFalse(self.claude.exists())

    def test_conflicting_copy_does_not_write_either_target(self):
        self.install("claude-code")
        modified = self.claude / "SKILL.md"
        modified.write_bytes(b"local notes")
        with self.assertRaises(FileExistsError):
            self.install()
        self.assertEqual(modified.read_bytes(), b"local notes")
        self.assertFalse(self.shared.exists())

    def test_unlisted_local_material_never_copied(self):
        self.install("claude-code")
        local = self.claude / "workflow_v3/local"
        local.mkdir()
        (local / "review.json").write_text("private", encoding="utf8")
        with patch.object(skill, "ROOT", self.claude):
            self.install("openclaw")
        self.assertFalse((self.shared / "workflow_v3/local").exists())

    def test_manifest_path_cannot_escape_package(self):
        self.install("codex")
        manifest = self.shared / "agents/skill-files.txt"
        with manifest.open("a", encoding="utf8") as handle:
            handle.write("../secret.psd\n")
        with patch.object(skill, "ROOT", self.shared), self.assertRaises(ValueError):
            self.install("claude-code")
        self.assertFalse(self.claude.exists())


if __name__ == "__main__":
    unittest.main()
