"""The release tool: tags and GitHub releases for the versions that have none.

It runs inside a throwaway repository with a bare `origin`, against the fake
`gh` in tests/fake_gh. `publish` must never be run in the checkout itself: it is
the real GitHub repository, and it would publish every missing release. Only the
read-only commands (`notes`, `manifests`) and `publish --dry-run` touch it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / ".github" / "scripts" / "release.py"
FAKE_GH = Path(__file__).resolve().parent / "fake_gh"
VERSIONS = ("0.1.0", "0.2.0", "0.3.0")


def changelog(*versions):
    return "# Changelog\n\n## [Unreleased]\n\n" + "".join(
        f"## [{v}] - 2026-01-01\n\n### Added\n\n- version {v}\n\n" for v in reversed(versions)
    )


INIT = "text_judge/__init__.py"


def init_py(version):
    return f'"""x"""\n\n__version__ = "{version}"\n'


class Repo:
    """A working repository whose `origin` is a bare repository next to it."""

    def __init__(self, root):
        self.root = root
        self.dir = root / "work"
        self.origin = root / "origin.git"
        self.releases_log = root / "releases.jsonl"
        self.env = {
            **os.environ,
            "PATH": f"{FAKE_GH}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_RELEASE_LOG": str(self.releases_log),
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
        }
        self.env.pop("FAKE_GH_RELEASE_FAIL", None)
        self.dir.mkdir()
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True, env=self.env)
        self._git("init", "-q")
        self._git("symbolic-ref", "HEAD", "refs/heads/main")
        self._git("remote", "add", "origin", str(self.origin))

    def _git(self, *args):
        subprocess.run(["git", *args], cwd=self.dir, check=True, env=self.env)

    def git(self, *args):
        out = subprocess.run(
            ["git", *args], cwd=self.dir, check=True, env=self.env, capture_output=True, text=True
        )
        return out.stdout.strip()

    def tool(self, *args, check=True, env=None):
        out = subprocess.run(
            [sys.executable, str(TOOL), *args],
            cwd=self.dir,
            capture_output=True,
            text=True,
            env={**self.env, **(env or {})},
        )
        if check:
            assert out.returncode == 0, f"release.py {' '.join(args)} failed: {out.stderr}"
        return out

    def write_manifests(self, plugin, package=None, project=None, codex=None):
        (self.dir / ".claude-plugin").mkdir(exist_ok=True)
        (self.dir / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": plugin}))
        (self.dir / ".codex-plugin").mkdir(exist_ok=True)
        (self.dir / ".codex-plugin" / "plugin.json").write_text(json.dumps({"version": codex or plugin}))
        (self.dir / "package.json").write_text(json.dumps({"version": package or plugin}))
        (self.dir / INIT).parent.mkdir(parents=True, exist_ok=True)
        (self.dir / INIT).write_text(init_py(project or plugin))

    def commit_version(self, version, sections=None, message=None):
        """Commit the four version files at `version` and a changelog with `sections`."""
        self.write_manifests(version)
        (self.dir / "CHANGELOG.md").write_text(changelog(*(sections or [version])))
        self._git("add", "-A")
        self._git("commit", "-qm", message or f"release {version}")
        return self.git("rev-parse", "HEAD")

    def history(self):
        """0.1.0, 0.2.0 and 0.3.0 in three commits, with only v0.1.0 tagged."""
        shas = {}
        for version in VERSIONS:
            shas[version] = self.commit_version(
                version, sections=[v for v in VERSIONS if v <= version]
            )
        self._git("tag", "-a", "v0.1.0", "-m", "x", shas["0.1.0"])
        self._git("push", "-q", "origin", "main", "v0.1.0")
        return shas

    def origin_tags(self):
        out = subprocess.run(
            ["git", "-C", str(self.origin), "tag", "-l"], text=True, capture_output=True, env=self.env
        )
        return out.stdout.split()

    def releases(self):
        if not self.releases_log.exists():
            return []
        return [json.loads(line) for line in self.releases_log.read_text().splitlines()]


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def run_in_checkout(*args):
    """Read-only commands, in the real checkout."""
    return subprocess.run(
        [sys.executable, str(TOOL), *args], cwd=ROOT, capture_output=True, text=True
    )


# --- the real checkout (read-only) -------------------------------------------


def test_notes_of_the_real_changelog():
    out = run_in_checkout("notes", "0.1.0")
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith("### ")
    assert "## [" not in out.stdout
    assert "predict" in out.stdout
    missing = run_in_checkout("notes", "9.9.9")
    assert missing.returncode == 1
    assert "CHANGELOG.md has no section for 9.9.9" in missing.stderr


def test_the_current_version_has_a_changelog_section():
    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert run_in_checkout("notes", version).returncode == 0


def test_the_changelog_has_unreleased_and_then_0_1_0():
    text = (ROOT / "CHANGELOG.md").read_text()
    positions = [text.index(h) for h in ("## [Unreleased]", "## [0.1.0] - 2026-12-19")]
    assert positions == sorted(positions)
    assert "## [0.0.1]" not in text
    assert "keepachangelog.com" in text


def test_the_four_version_files_of_the_checkout_agree():
    out = run_in_checkout("manifests")
    assert out.returncode == 0, out.stderr
    assert "are all at" in out.stdout
    assert INIT in out.stdout and "package.json" in out.stdout
    assert "pyproject.toml" not in out.stdout
    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert json.loads((ROOT / "package.json").read_text())["version"] == version
    import re
    init = (ROOT / INIT).read_text()
    assert re.search(r'(?m)^__version__ = "%s"$' % re.escape(version), init)


def test_publish_dry_run_in_the_checkout_lists_the_current_version_and_creates_nothing():
    tags_before = subprocess.run(
        ["git", "tag", "-l"], cwd=ROOT, capture_output=True, text=True
    ).stdout
    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    out = run_in_checkout("publish", "--dry-run")
    assert out.returncode == 0, out.stderr
    if f"v{version}" in tags_before.split():  # once the release exists
        assert "nothing to release" in out.stdout
    else:
        assert out.stdout.startswith(f"would release v{version} at ")
    assert subprocess.run(
        ["git", "tag", "-l"], cwd=ROOT, capture_output=True, text=True
    ).stdout == tags_before


# --- manifests ---------------------------------------------------------------


def test_manifests_that_agree_pass(repo):
    repo.write_manifests("0.2.0")
    out = repo.tool("manifests")
    assert "are all at 0.2.0" in out.stdout


@pytest.mark.parametrize(
    "kwargs, culprit",
    [
        ({"codex": "0.1.0"}, ".codex-plugin/plugin.json has 0.1.0"),
        ({"package": "0.1.0"}, "package.json has 0.1.0"),
        ({"project": "0.1.0"}, f"{INIT} has 0.1.0"),
        ({"package": "0.3.0", "project": "0.1.0"}, f"{INIT} has 0.1.0"),
    ],
)
def test_manifests_that_disagree_fail(repo, kwargs, culprit):
    repo.write_manifests("0.2.0", **kwargs)
    out = repo.tool("manifests", check=False)
    assert out.returncode == 1
    assert "disagree" in out.stderr
    assert culprit in out.stderr
    assert ".claude-plugin/plugin.json has 0.2.0" in out.stderr


@pytest.mark.parametrize("name", [".claude-plugin/plugin.json", "package.json"])
@pytest.mark.parametrize("broken", ["{}", "not json", '{"version": 2}'])
def test_a_json_manifest_without_a_readable_version_fails(repo, name, broken):
    repo.write_manifests("0.2.0")
    (repo.dir / name).write_text(broken)
    out = repo.tool("manifests", check=False)
    assert out.returncode == 1
    assert f"{name} has no version" in out.stderr


@pytest.mark.parametrize("broken", [
    "",
    "def (:\n",  # not Python
    "x = 1\n",  # no __version__
    "__version__ = 2\n",  # not a string
    "from other import __version__\n",  # not a literal
    "import importlib.metadata\n__version__ = importlib.metadata.version('x')\n",  # a lookup, not a literal
])
def test_an_init_without_a_version_literal_fails(repo, broken):
    repo.write_manifests("0.2.0")
    (repo.dir / INIT).write_text(broken)
    out = repo.tool("manifests", check=False)
    assert out.returncode == 1
    assert f"{INIT} has no version" in out.stderr


def test_the_init_is_read_without_importing_it(repo):
    repo.write_manifests("0.2.0")
    (repo.dir / INIT).write_text(
        'raise SystemExit("imported")\n__version__: str = "0.2.0"\n')
    out = repo.tool("manifests")
    assert "are all at 0.2.0" in out.stdout


def test_an_init_that_disagrees_with_plugin_json_fails_and_names_the_files(repo):
    repo.write_manifests("0.2.0")
    (repo.dir / INIT).write_text('__version__ = "0.1.9"\n')
    out = repo.tool("manifests", check=False)
    assert out.returncode == 1
    assert "disagree" in out.stderr
    assert f"{INIT} has 0.1.9" in out.stderr
    assert ".claude-plugin/plugin.json has 0.2.0" in out.stderr


@pytest.mark.parametrize("name", ["package.json", INIT, ".claude-plugin/plugin.json"])
def test_a_missing_manifest_fails(repo, name):
    repo.write_manifests("0.2.0")
    (repo.dir / name).unlink()
    out = repo.tool("manifests", check=False)
    assert out.returncode == 1
    assert f"{name} has no version" in out.stderr


# --- versions and pending ----------------------------------------------------


def test_versions_and_pending(repo):
    shas = repo.history()
    listed = repo.tool("versions").stdout.splitlines()
    assert listed == [f"{v} {shas[v]}" for v in VERSIONS]
    assert repo.tool("pending").stdout.splitlines() == ["0.3.0 " + shas["0.3.0"]]
    assert repo.tool("pending", "--all").stdout.splitlines() == [
        "0.2.0 " + shas["0.2.0"],
        "0.3.0 " + shas["0.3.0"],
    ]


def test_a_reverted_version_is_listed_once_at_its_first_commit(repo):
    shas = repo.history()
    repo.commit_version("0.2.0", sections=list(VERSIONS))
    listed = repo.tool("versions").stdout
    assert [l.split()[0] for l in listed.splitlines()] == list(VERSIONS)
    assert f"0.2.0 {shas['0.2.0']}" in listed


def test_the_unused_skeleton_version_is_never_pending(repo):
    skeleton = repo.commit_version("0.0.1")
    repo.commit_version("0.1.0", sections=["0.1.0"])
    assert repo.tool("versions").stdout.splitlines()[0] == f"0.0.1 {skeleton}"
    assert [l.split()[0] for l in repo.tool("pending", "--all").stdout.splitlines()] == ["0.1.0"]
    out = repo.tool("publish", "--all")
    assert out.stdout.count("released") == 1
    assert repo.origin_tags() == ["v0.1.0"]


# --- publish -----------------------------------------------------------------


def test_publish_the_current_version(repo):
    shas = repo.history()
    out = repo.tool("publish")
    assert out.stdout.strip() == "released v0.3.0 at " + shas["0.3.0"][:7]
    assert repo.origin_tags() == ["v0.1.0", "v0.3.0"]
    assert repo.git("cat-file", "-t", "v0.3.0") == "tag"
    assert repo.git("rev-parse", "v0.3.0^{commit}") == shas["0.3.0"]
    remote = subprocess.run(
        ["git", "-C", str(repo.origin), "rev-parse", "v0.3.0^{commit}"],
        text=True, capture_output=True, env=repo.env,
    ).stdout.strip()
    assert remote == shas["0.3.0"]
    (call,) = repo.releases()
    assert call["args"][0] == "v0.3.0"
    assert "--verify-tag" in call["args"]
    assert call["args"][call["args"].index("--title") + 1] == "text-judge 0.3.0"
    assert "--latest=true" in call["args"]
    assert "- version 0.3.0" in call["notes"]
    assert "## [" not in call["notes"]
    assert "version 0.2.0" not in call["notes"]
    assert repo.git("tag", "-l", "-n1", "v0.3.0").endswith("text-judge 0.3.0")
    assert "nothing to release" in repo.tool("publish").stdout
    assert len(repo.releases()) == 1


def test_publish_all_goes_oldest_first_and_only_the_highest_is_latest(repo):
    shas = repo.history()
    out = repo.tool("publish", "--all")
    assert out.stdout.splitlines() == [
        "released v0.2.0 at " + shas["0.2.0"][:7],
        "released v0.3.0 at " + shas["0.3.0"][:7],
    ]
    for version in ("0.2.0", "0.3.0"):
        assert repo.git("rev-parse", f"v{version}^{{commit}}") == shas[version]
        assert repo.git("cat-file", "-t", f"v{version}") == "tag"
    first, second = repo.releases()
    assert first["args"][0] == "v0.2.0" and "--latest=false" in first["args"]
    assert second["args"][0] == "v0.3.0" and "--latest=true" in second["args"]
    assert "nothing to release: every version has a tag" in repo.tool("publish", "--all").stdout


def test_versions_compare_as_numbers(repo):
    repo.commit_version("0.9.0")
    repo.commit_version("0.10.0", sections=["0.9.0", "0.10.0"])
    repo.tool("publish", "--all")
    calls = {c["args"][0]: c["args"] for c in repo.releases()}
    assert "--latest=true" in calls["v0.10.0"]
    assert "--latest=false" in calls["v0.9.0"]


def test_a_missing_changelog_section_creates_nothing(repo):
    repo.history()
    repo.commit_version("0.4.0", sections=list(VERSIONS))
    out = repo.tool("publish", check=False)
    assert out.returncode == 1
    assert "0.4.0" in out.stderr
    assert repo.git("tag", "-l") == "v0.1.0"
    assert repo.origin_tags() == ["v0.1.0"]
    assert repo.releases() == []


def test_a_missing_section_in_a_backfill_names_the_version_and_creates_nothing(repo):
    repo.commit_version("0.1.0")
    repo.commit_version("0.2.0", sections=["0.1.0"])
    repo.commit_version("0.3.0", sections=["0.3.0"])
    out = repo.tool("publish", "--all", check=False)
    assert out.returncode == 1
    assert "0.2.0" in out.stderr
    assert repo.git("tag", "-l") == ""
    assert repo.releases() == []


def test_dry_run_creates_nothing(repo):
    shas = repo.history()
    out = repo.tool("publish", "--all", "--dry-run")
    assert out.stdout.splitlines() == [
        "would release v0.2.0 at " + shas["0.2.0"][:7],
        "would release v0.3.0 at " + shas["0.3.0"][:7],
    ]
    assert repo.git("tag", "-l") == "v0.1.0"
    assert repo.origin_tags() == ["v0.1.0"]
    assert repo.releases() == []


def test_a_commit_that_does_not_change_the_version_releases_nothing(repo):
    repo.history()
    repo.tool("publish")
    (repo.dir / "other.txt").write_text("x\n")
    repo._git("add", "other.txt")
    repo._git("commit", "-qm", "unrelated")
    assert "nothing to release: v0.3.0 already exists" in repo.tool("publish").stdout
    assert len(repo.releases()) == 1


def test_a_failed_release_keeps_the_tag_and_says_how_to_finish(repo):
    repo.history()
    out = repo.tool("publish", check=False, env={"FAKE_GH_RELEASE_FAIL": "1"})
    assert out.returncode == 1
    assert "gh release create v0.3.0 --verify-tag" in out.stderr
    assert "v0.3.0" in repo.origin_tags()


# --- the workflows (text only: no YAML parser in the standard library) -------


def test_the_release_workflow():
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    for needle in (
        "branches: [main]", "workflow_dispatch:", "backfill:", "type: boolean",
        "contents: write", "fetch-depth: 0", "release.py publish --all",
        "release.py publish\n", "BACKFILL: ${{ inputs.backfill }}",
    ):
        assert needle in text, needle
    # The input goes through the environment, never into the script itself.
    script = text[text.index("run: |\n          if"):]
    assert "${{" not in script


def test_ci_runs_the_tests_on_two_pythons_and_checks_the_manifests():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert 'python-version: ["3.10", "3.13"]' in text
    assert "actions/setup-python@v7" in text
    assert "actions/checkout@v7" in text
    assert "python -m pytest -q" in text
    assert "pull_request:" in text and "branches: [main]" in text
    assert "release.py manifests" in text
    assert 'release.py notes "$version"' in text
    assert "claude plugin validate" in text  # only as the comment saying it is not run
    assert "run: claude plugin validate" not in text
    assert "actions/setup-node@v7" in text
    assert 'node-version: "22"' in text
    assert "for f in .claude-plugin/*.json .codex-plugin/*.json package.json; do" in text
    assert "uv" not in text.split()


def test_the_release_title_and_messages_name_this_project():
    tool = TOOL.read_text()
    assert "issue-pilot" not in tool and "bib-curator" not in tool
    assert '"text-judge %s" % version' in tool
    assert 'NEVER_RELEASED = {"0.0.1"}' in tool


def test_no_workflow_or_contributing_mentions_what_text_judge_does_not_have():
    files = [ROOT / "CONTRIBUTING.md", TOOL, *(ROOT / ".github" / "workflows").glob("*.yml")]
    for path in files:
        text = path.read_text()
        for word in ("pyproject.toml", "PyPI", "uv run", "bib_curator", "bib-curator"):
            assert word not in text, (path.name, word)


def test_contributing_has_its_sections_and_the_readme_points_at_it():
    readme = (ROOT / "README.md").read_text()
    assert "(CONTRIBUTING.md)" in readme and "(CHANGELOG.md)" in readme
    assert readme.index("## Contributing") < readme.index("## License")
    contributing = (ROOT / "CONTRIBUTING.md").read_text()
    for heading in ("## Ground rules", "## Running the tests", "## Trying a checkout",
                    "## The website", "## Changing a command file", "## Releasing"):
        assert heading in contributing, heading
    assert "python3 -m pytest -q && claude plugin validate ." in contributing
    assert "`package.json` (the opencode plugin's package)" in contributing
    assert "Node.js 18 or newer" in contributing
    assert "gh api -X POST repos/INGEOTEC/text-judge/pages -f build_type=workflow" in contributing
    assert "gh repo edit INGEOTEC/text-judge --homepage https://ingeotec.github.io/text-judge/" in contributing


def test_contributing_names_only_files_that_exist():
    import re

    text = (ROOT / "CONTRIBUTING.md").read_text()
    names = set(re.findall(r"`((?:tests|scripts|text_judge|commands|docs|quarto|\.github)/[A-Za-z0-9_./-]+\.[a-z]+)`", text))
    names |= set(re.findall(r"`(\.claude-plugin/[a-z.]+)`", text))
    names |= {"CHANGELOG.md", "README.md"}
    assert len(names) > 10
    for name in names:
        assert (ROOT / name).exists(), name


def test_the_init_of_the_package_says_the_version_of_the_plugin():
    import importlib

    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    sys.path.insert(0, str(ROOT))
    try:
        assert importlib.import_module("text_judge").__version__ == version
    finally:
        sys.path.remove(str(ROOT))
