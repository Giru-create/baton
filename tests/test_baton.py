"""Unit tests for Baton using only Python's built-in unittest."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
BATON_SCRIPT = str(REPO_ROOT / "baton.py")


class BatonCLITestCase(unittest.TestCase):
    """End-to-end tests for Baton in isolated temporary directories."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def run_baton(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run `python -m baton ...` inside `self.workdir`."""
        env_cmd = [sys.executable, BATON_SCRIPT, *args]
        return subprocess.run(
            env_cmd,
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

    def init_git_repo(self) -> None:
        """Initialize a Git repository in `self.workdir`."""
        subprocess.run(
            ["git", "init"],
            cwd=self.workdir,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.email", "test@example.com"],
            cwd=self.workdir,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Test User"],
            cwd=self.workdir,
            check=True,
            capture_output=True,
        )

    def test_init_creates_state_agents_and_gitignore(self) -> None:
        res = self.run_baton("init", "--goal", "Build feature X")
        self.assertEqual(res.returncode, 0)

        state_path = self.workdir / ".baton" / "state.json"
        self.assertTrue(state_path.is_file())
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["goal"], "Build feature X")
        self.assertEqual(state["status"], "Just started")

        self.assertTrue((self.workdir / ".baton" / "history").is_dir())
        self.assertTrue((self.workdir / "AGENTS.md").is_file())

        gitignore = (self.workdir / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".baton/", gitignore.splitlines())
        self.assertIn(".gitignore", res.stdout)

    def test_init_twice_preserves_state_and_does_not_duplicate(self) -> None:
        self.init_git_repo()
        first = self.run_baton("init", "--goal", "Original goal")
        self.assertEqual(first.returncode, 0)

        original_state = (self.workdir / ".baton" / "state.json").read_text(
            encoding="utf-8"
        )

        second = self.run_baton("init", "--goal", "New goal")
        self.assertEqual(second.returncode, 0)

        after_state = (self.workdir / ".baton" / "state.json").read_text(
            encoding="utf-8"
        )
        self.assertEqual(original_state, after_state)

        hook_text = (self.workdir / ".git" / "hooks" / "post-commit").read_text(
            encoding="utf-8"
        )
        hook_lines = [
            line
            for line in hook_text.splitlines()
            if "baton save --from-git --quiet" in line
        ]
        self.assertEqual(len(hook_lines), 1)
        self.assertEqual(hook_text.count("# Baton auto-save"), 1)

        agents_text = (self.workdir / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(agents_text.count("## Baton Project Memory"), 1)

        gitignore_lines = (self.workdir / ".gitignore").read_text(
            encoding="utf-8"
        ).splitlines()
        self.assertEqual(gitignore_lines.count(".baton/"), 1)

    def test_save_and_resume(self) -> None:
        self.run_baton("init", "--goal", "Fix login")
        save_res = self.run_baton(
            "save",
            "--status",
            "Halfway done",
            "--note",
            "Used JWT tokens",
            "--next-step",
            "Add tests",
        )
        self.assertEqual(save_res.returncode, 0)

        resume_res = self.run_baton("resume")
        self.assertEqual(resume_res.returncode, 0)
        self.assertIn("# Baton Project Memory", resume_res.stdout)
        self.assertIn("Fix login", resume_res.stdout)
        self.assertIn("Used JWT tokens", resume_res.stdout)
        self.assertIn("Add tests", resume_res.stdout)

    def test_missing_state_json_exits_without_traceback(self) -> None:
        for cmd in (("resume",), ("save", "--note", "hello")):
            res = self.run_baton(*cmd)
            self.assertEqual(res.returncode, 1)
            self.assertIn("baton init", res.stdout)
            self.assertNotIn("Traceback", res.stderr)
            self.assertNotIn("Traceback", res.stdout)

    def test_corrupted_state_json_exits_without_traceback(self) -> None:
        self.run_baton("init")
        (self.workdir / ".baton" / "state.json").write_text(
            "{not valid json", encoding="utf-8"
        )
        for cmd in (("resume",), ("save", "--note", "hello")):
            res = self.run_baton(*cmd)
            self.assertEqual(res.returncode, 1)
            self.assertIn("invalid JSON", res.stdout)
            self.assertNotIn("Traceback", res.stderr)
            self.assertNotIn("Traceback", res.stdout)

    def test_history_capped_at_20(self) -> None:
        self.run_baton("init")
        for i in range(25):
            res = self.run_baton("save", "--quiet", "--note", f"Decision {i}")
            self.assertEqual(res.returncode, 0)

        history_files = list((self.workdir / ".baton" / "history").iterdir())
        self.assertEqual(len(history_files), 20)

    def test_hook_installed_once_with_fallback_and_non_blocking_commit(self) -> None:
        self.init_git_repo()
        self.run_baton("init")

        hook_path = self.workdir / ".git" / "hooks" / "post-commit"
        self.assertTrue(hook_path.is_file())
        hook_text = hook_path.read_text(encoding="utf-8")
        self.assertIn("baton save --from-git --quiet", hook_text)
        self.assertIn("python -m baton save --from-git --quiet", hook_text)
        self.assertIn("|| true", hook_text)

        (self.workdir / "demo.txt").write_text("hello", encoding="utf-8")
        subprocess.run(
            ["git", "add", "demo.txt"],
            cwd=self.workdir,
            check=True,
            capture_output=True,
        )
        commit_res = subprocess.run(
            ["git", "commit", "-m", "Test commit"],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(commit_res.returncode, 0)

    def test_secret_redaction_and_warning(self) -> None:
        self.run_baton("init")
        res = self.run_baton(
            "save",
            "--note",
            "Set api_key=abc123 password=hunter2 secret=mysec token=tok99 sk-proj12345 ghp_xyz987",
        )
        self.assertEqual(res.returncode, 0)
        self.assertIn("Warning:", res.stdout)
        self.assertIn("[REDACTED]", res.stdout)

        state = json.loads(
            (self.workdir / ".baton" / "state.json").read_text(encoding="utf-8")
        )
        saved_note = state["decisions"][0]
        for secret_val in ("abc123", "hunter2", "mysec", "tok99", "sk-proj12345", "ghp_xyz987"):
            self.assertNotIn(secret_val, saved_note)
        self.assertIn("[REDACTED]", saved_note)

    def test_version_is_0_1_0(self) -> None:
        pyproject = tomllib.loads(
            (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        )
        self.assertEqual(pyproject["project"]["version"], "0.1.0")
        sys.path.insert(0, str(REPO_ROOT))
        try:
            import baton

            self.assertEqual(baton.__version__, "0.1.0")
        finally:
            sys.path.pop(0)


if __name__ == "__main__":
    unittest.main()
