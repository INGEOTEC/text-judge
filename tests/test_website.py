"""The website in quarto/ must not drift from the rest of the repository.

Standard library only, and no Quarto: the tests run anywhere. What is checked is
structure (a link that no longer resolves, a renamed command, a changed install
line, a page that stopped matching its source), not prose. The render itself is
checked locally and by .github/workflows/website.yml.
"""

import argparse
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
QUARTO = ROOT / "quarto"
PAGES = QUARTO / "pages"
README = (ROOT / "README.md").read_text()

NAVBAR_PAGES = [
    "index.qmd",
    "pages/install.qmd",
    "pages/how-it-works.qmd",
    "pages/label.qmd",
    "pages/engines.qmd",
    "pages/configuration.qmd",
    "pages/command-line.qmd",
    "pages/privacy.qmd",
    "pages/delitos.qmd",
]
INSTALL_LINES = [
    "/plugin marketplace add INGEOTEC/plugins",
    "/plugin install text-judge@ingeotec",
    "copilot plugin marketplace add INGEOTEC/plugins",
    "copilot plugin install text-judge@ingeotec",
    "opencode plugin add git+https://github.com/INGEOTEC/text-judge",
    "git clone https://github.com/INGEOTEC/text-judge",
    "python3 scripts/install_opencode.py",
]
HOST_LINKS = {
    "Claude Code": "https://claude.com/product/claude-code",
    "GitHub Copilot CLI": "https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli",
    "opencode": "https://opencode.ai",
}
SITE_URL = "https://ingeotec.github.io/text-judge/"


def qmd_files():
    return sorted(QUARTO.rglob("*.qmd"))


def is_external(target):
    return re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) is not None or target.startswith("#")


def github_slug(heading):
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return slug.replace(" ", "-")


def anchors_of(path):
    """Explicit {#id}s and the slug of every heading (fenced code skipped)."""
    anchors, in_code = set(), False
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        match = re.match(r"^#{1,6} (.*)$", line)
        if in_code or not match:
            continue
        title = match.group(1)
        explicit = re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", title)
        if explicit:
            anchors.add(explicit.group(1))
            title = title[: explicit.start()]
        anchors.add(github_slug(title))
    return anchors


@pytest.fixture(scope="module")
def config():
    return (QUARTO / "_quarto.yml").read_text()


def page(name):
    return (QUARTO / name).read_text()


# --- _quarto.yml -------------------------------------------------------------


def test_every_local_href_exists(config):
    hrefs = [h.strip("\"'") for h in re.findall(r"^\s*-?\s*href:\s*(\S+)\s*$", config, re.M)]
    local = [h for h in hrefs if not is_external(h)]
    assert local
    for href in local:
        assert (QUARTO / href).is_file(), href


@pytest.mark.parametrize("name", NAVBAR_PAGES)
def test_every_page_is_in_the_navbar(config, name):
    assert re.search(r"href:\s*" + re.escape(name), config)
    assert (QUARTO / name).is_file()


def test_there_is_no_page_outside_the_navbar(config):
    found = {str(path.relative_to(QUARTO)) for path in qmd_files()}
    assert found == set(NAVBAR_PAGES)


def test_site_metadata(config):
    assert f"site-url: {SITE_URL}" in config
    assert "repo-url: https://github.com/INGEOTEC/text-judge" in config
    assert 'title: "text-judge"' in config
    assert "Code under the Apache 2.0 license" in config
    assert re.search(r"(?m)^lang: en$", config)


def test_theme_file_exists(config):
    assert (QUARTO / "style.scss").is_file()
    assert "style.scss" in config


def test_build_products_are_not_tracked():
    ignore = (QUARTO / ".gitignore").read_text().split()
    assert "/_site/" in ignore
    assert "/.quarto/" in ignore
    assert "**/*.quarto_ipynb" in ignore


def test_favicon_and_navbar_logo_are_the_symbol_and_exist(config):
    for key in ("favicon", "logo"):
        values = re.findall(r"(?m)^\s*%s:\s*(\S+)\s*$" % key, config)
        assert values == ["logo/text-judge-symbol.svg"], key
        assert (QUARTO / values[0]).is_file()


def test_navbar_logo_has_an_explicit_height():
    scss = (QUARTO / "style.scss").read_text()
    rules = re.findall(r"([^{}]*\.navbar-(?:brand img|logo)[^{}]*)\{([^}]*)\}", scss)
    assert any(re.search(r"(?<!-)height:\s*\d", body) for _, body in rules)


def test_style_uses_the_palette_accent():
    assert "#6d28d9" in (QUARTO / "style.scss").read_text().lower()


# --- links between pages -----------------------------------------------------


def test_relative_links_between_pages_resolve():
    checked = 0
    for path in qmd_files():
        for target in re.findall(r"\]\(([^)\s]+)\)", path.read_text()):
            if is_external(target):
                continue
            file = target.split("#", 1)[0]
            if not file:
                continue
            checked += 1
            assert (path.parent / file).is_file(), (str(path), target)
    assert checked > 0


def test_every_link_points_at_an_anchor_that_exists():
    checked = 0
    for path in qmd_files():
        for target in re.findall(r"\]\(([^)\s]+)\)", path.read_text()):
            if target.startswith("#"):
                file, anchor = path, target[1:]
            elif is_external(target) or "#" not in target:
                continue
            else:
                name, anchor = target.split("#", 1)
                file = path.parent / name
            checked += 1
            assert anchor in anchors_of(file), (str(path), target)
    assert checked > 0


def test_no_page_and_no_navbar_entry_points_at_the_readme(config):
    assert "README" not in config
    for path in qmd_files():
        assert "README" not in path.read_text(), str(path)


def test_the_readme_links_to_the_site():
    assert SITE_URL in README
    assert README.index(SITE_URL) < README.index("## Stage 1: predict")
    assert "## Install" in README
    assert README.index("## Install") < README.index("## Stage 1: predict")


# --- content that must match the README and the repository -------------------


def test_install_page_has_every_install_line_and_so_does_the_readme():
    install = page("pages/install.qmd")
    for line in INSTALL_LINES:
        assert line in install, line
        assert line in README, line


def test_install_page_documents_both_opencode_routes_and_not_to_combine_them():
    install = page("pages/install.qmd")
    section = install.split("## opencode {#opencode}", 1)[1].split("\n## ", 1)[0]
    assert section.index("opencode plugin add git+https://github.com/INGEOTEC/text-judge") < section.index(
        "python3 scripts/install_opencode.py")
    assert "**As plain files, without the plugin system.**" in section
    assert "**Do not combine the two routes**" in section
    assert "python3 scripts/install_opencode.py --uninstall" in section
    assert "opencode plugin update" in section
    assert "opencode plugin remove git+https://github.com/INGEOTEC/text-judge" in section
    assert "no clone" in section


def test_the_readme_gives_the_plugin_route_first_and_the_plain_files_second():
    section = README.split("### opencode\n", 1)[1].split("\n## ", 1)[0]
    assert section.index("opencode plugin add git+https://github.com/INGEOTEC/text-judge") < section.index(
        "python3 scripts/install_opencode.py")
    assert "Do not combine the two routes" in re.sub(r"\s+", " ", section)


def test_nothing_says_that_opencode_needs_a_clone_or_has_no_plugin():
    for path in [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *qmd_files()]:
        text = path.read_text()
        assert "has no opencode plugin" not in text, str(path)
        assert "does not read Claude Code plugins. Install the commands from a clone" not in text, str(path)
        assert "opencode does not load this plugin" not in text, str(path)


def test_install_page_has_a_section_for_each_way_to_install():
    anchors = anchors_of(PAGES / "install.qmd")
    for anchor in ("requirements", "claude-code", "github-copilot-cli", "opencode", "codex", "the-cli-alone"):
        assert anchor in anchors


def test_every_command_is_on_the_command_line_page():
    text = page("pages/command-line.qmd")
    stems = [p.stem for p in sorted((ROOT / "commands").glob("*.md"))]
    assert stems
    for stem in stems:
        assert f"/text-judge:{stem}" in text, stem


def cli_subcommands():
    from text_judge.cli import build_parser

    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return sorted(n for n in action.choices if not n.startswith("_"))
    raise AssertionError("no subparsers")


def test_every_cli_subcommand_is_documented():
    text = page("pages/command-line.qmd")
    names = cli_subcommands()
    assert len(names) >= 18
    for name in names:
        assert re.search(r"(?m)^\| `%s[ `]" % re.escape(name), text), name


def test_every_exit_code_is_documented():
    text = page("pages/command-line.qmd")
    for code in "02345":
        assert re.search(r"(?m)^\| %s \|" % code, text), code


def test_home_page_lead_and_the_readme_name_the_three_hosts_with_their_links():
    home = page("index.qmd")
    lead = home.split("::: {.home-lead}", 1)[1].split(":::", 1)[0]
    flat_lead = re.sub(r"\s+", " ", lead)
    flat_readme = re.sub(r"\s+", " ", README)
    for host, link in HOST_LINKS.items():
        assert f"[{host}]({link})" in flat_lead, host
        assert f"[{host}]({link})" in flat_readme, host


def test_home_page_shows_the_install_line_of_each_host():
    home = page("index.qmd")
    for line in (
        "/plugin install text-judge@ingeotec",
        "copilot plugin install text-judge@ingeotec",
        "opencode plugin add git+https://github.com/INGEOTEC/text-judge",
    ):
        assert line in home


def test_home_page_and_command_line_page_give_the_opencode_spelling():
    assert "/text-judge/" in page("index.qmd")
    assert "/text-judge/" in page("pages/command-line.qmd")


def test_home_page_has_the_where_it_runs_table_and_the_pillars():
    home = page("index.qmd")
    assert "## Where it runs" in home
    assert "| Classification engine |" in home
    assert "{.pillars}" in home and home.count("{.pillar}") >= 3
    assert "/text-judge:init" in home


def test_configuration_page_has_its_two_sections():
    anchors = anchors_of(PAGES / "configuration.qmd")
    assert {"settings", "limits"} <= anchors


def test_each_page_has_a_title():
    for path in qmd_files():
        assert re.match(r'---\ntitle: "[^"]+"\n', path.read_text()), str(path)


# --- pages that carry a document of the repository whole ---------------------


def collapse(text):
    return re.sub(r"\s+", " ", text).strip()


def sections(text, level="## "):
    """{heading line: body up to the next heading of the same level}."""
    found, current, in_code = {}, None, False
    for line in text.splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if not in_code and line.startswith(level):
            current = line
            found[current] = []
        elif current is not None:
            found[current].append(line)
    return {k: "\n".join(v) for k, v in found.items()}


def test_privacy_page_carries_docs_privacy():
    source = (ROOT / "docs" / "privacy.md").read_text()
    site = page("pages/privacy.qmd")
    site_lines = set(site.splitlines())
    parts = sections(source)
    assert len(parts) >= 8
    for heading in parts:
        assert heading in site_lines, heading
    flat_site = collapse(site)
    for heading in ("## In one paragraph", "## A paragraph for your ethics committee"):
        assert collapse(parts[heading]) in flat_site, heading


def test_delitos_page_carries_the_claude_haiku_replication():
    source = (ROOT / "docs" / "replication" / "delitos-claude-haiku.md").read_text()
    site = page("pages/delitos.qmd")
    site_lines = set(site.splitlines())
    parts = sections(source)
    assert len(parts) >= 5
    for heading in parts:
        assert "#" + heading in site_lines, heading
    tables = [line.strip() for line in source.splitlines() if line.startswith("|")]
    assert tables
    for row in tables:
        assert row in site_lines, row


# --- self-contained site -----------------------------------------------------


def test_nothing_is_fetched_from_a_third_party():
    scss = (QUARTO / "style.scss").read_text()
    assert "@import url(" not in scss
    assert "fonts.googleapis" not in scss and "fonts.gstatic" not in scss
    assert "url(http" not in scss
    for path in [QUARTO / "_quarto.yml", *qmd_files()]:
        text = path.read_text()
        assert "fonts.googleapis" not in text, str(path)
        assert not re.search(r"<(?:script|link)[^>]+(?:src|href)=\"https?://", text), str(path)
        assert not re.search(r"!\[[^\]]*\]\(https?://", text), str(path)


# --- the workflow ------------------------------------------------------------


@pytest.fixture(scope="module")
def workflow():
    return (ROOT / ".github" / "workflows" / "website.yml").read_text()


def test_workflow_renders_quarto_and_uploads_the_site(workflow):
    assert re.search(r"quarto render quarto", workflow)
    assert re.search(r"path:\s*quarto/_site", workflow)
    assert re.search(r"version:\s*1\.9\.38", workflow)


def test_workflow_builds_on_pull_requests_and_deploys_only_from_main(workflow):
    assert re.search(r"(?m)^\s*pull_request:", workflow)
    assert '"quarto/**"' in workflow
    assert "github.ref == 'refs/heads/main'" in workflow
    assert "github.event_name != 'pull_request'" in workflow


def test_workflow_uses_the_node_24_actions(workflow):
    for action in (
        "actions/checkout@v7",
        "quarto-dev/quarto-actions/setup@v2",
        "actions/upload-pages-artifact@v5",
        "actions/deploy-pages@v5",
    ):
        assert action in workflow, action


def test_workflow_comment_names_this_repository(workflow):
    assert "repos/INGEOTEC/text-judge/pages" in workflow
    assert "bib-curator" not in workflow
    assert "issue-pilot" not in workflow


def test_manifest_homepages_are_untouched():
    # The plugin's manifest keeps the repository as its homepage, as the sibling plugins do.
    for name in (".claude-plugin/plugin.json", "package.json"):
        path = ROOT / name
        if path.is_file():
            assert "ingeotec.github.io" not in path.read_text(), name


def test_classification_engines_are_documented_separately_from_plugin_hosts():
    from text_judge.engines import ENGINES

    for engine in ENGINES:
        for text in (README, page("index.qmd"), page("pages/install.qmd"),
                     page("pages/privacy.qmd"), (ROOT / "CONTRIBUTING.md").read_text()):
            assert f"`{engine}`" in text
        assert f"--engine {engine}" in page("pages/engines.qmd")


def test_codex_setup_and_limits():
    for name in NAVBAR_PAGES:
        assert "Codex" in page(name), name
    settings = page("pages/configuration.qmd")
    for key in ("models.codex", "limits.codex.calls_per_5h", "limits.codex.calls_per_day"):
        assert key in settings
    assert "--engine codex" in page("pages/command-line.qmd")


def test_delitos_codex_examples_parse_without_running():
    import shlex
    from text_judge.cli import build_parser

    running = sections(page("pages/delitos.qmd"))["## Running it {#running-it}"]
    example = running.split("{#codex-run}", 1)[1].replace("\\\n", " ")
    parser = build_parser()
    commands = [parser.parse_args(shlex.split(line)) for line in
                re.findall(r"^python3 -m text_judge (.+)$", example, re.M)]
    assert "config models codex" in example
    pilot, full = [args for args in commands if args.command == "predict"]
    assert pilot.limit == 2 and full.limit is None and pilot.out != full.out
    for args in (pilot, full):
        assert args.engine == "codex" and args.model == "$MODEL"
        assert args.dataset == "delitos" and args.rubric == "examples/delitos/rubric.json"
    report, = [args for args in commands if args.command == "report"]
    assert report.results == full.out and report.reference_delitos
    assert report.dataset == full.dataset and report.rubric == full.rubric


def test_codex_install_is_a_peer_with_complete_setup():
    import shlex
    from text_judge.cli import build_parser

    install = page("pages/install.qmd")
    heading = "## Codex CLI {#codex}"
    headings = re.findall(r"^## .+$", install, re.M)
    assert headings.count(heading) == 1
    i = headings.index(heading)
    assert headings[i-1:i+2] == ["## opencode {#opencode}", heading,
                                 "## The CLI alone {#the-cli-alone}"]
    setup = sections(install)[heading]
    assert "delitos.qmd#codex-run" in setup
    readme = sections(README)["## Install"]
    assert "### Codex CLI" in readme
    for body in (setup, sections(readme, "### ")["### Codex CLI"]):
        for step in ("npm install -g @openai/codex", "command -v codex", "codex --version",
                     "codex login status", "https://learn.chatgpt.com/docs/codex/cli",
                     "https://learn.chatgpt.com/docs/developer-commands?surface=cli",
                     "git clone https://github.com/INGEOTEC/text-judge", "cd text-judge"):
            assert step in body
        commands = re.findall(r"^python3 -m text_judge (.+)$", body, re.M)
        assert commands == ["config engines", "config models codex",
                            "config set --project engine codex",
                            'config set --project models.codex "$MODEL"']
        for command in commands:
            build_parser().parse_args(shlex.split(command))


def test_codex_install_navigation():
    where = sections(page("index.qmd"))["## Where it runs"]
    row, = [line for line in where.splitlines() if line.startswith("|") and "Codex CLI" in line]
    assert "(pages/install.qmd#codex)" in row
    assert "python3 -m text_judge config models codex" in row
    engines = page("pages/engines.qmd")
    heading = "## Codex CLI {#codex}"
    assert engines.splitlines().count(heading) == 1
    assert "(install.qmd#codex)" in sections(engines)[heading]
    assert f"({SITE_URL}pages/install.html#codex)" in README
    for name in ("configuration", "command-line", "label", "delitos"):
        assert "(install.qmd#codex)" in page(f"pages/{name}.qmd")


def test_codex_skill_installation():
    for body in (README, page("pages/install.qmd")):
        assert "codex/skills/text-judge-*" in body
        assert "Only after the maintainer lists" in body
        assert "codex plugin marketplace add INGEOTEC/plugins\ncodex plugin add text-judge@ingeotec" in body
        for verb in ("init", "define", "pilot", "classify", "label", "status"):
            assert "$text-judge-" + verb in body
            assert "$text-judge-" + verb in page("pages/command-line.qmd")
    assert "$text-judge-label" in page("index.qmd")


def test_verified_luna_replication():
    path = "docs/replication/delitos-codex-luna.md"
    record = (ROOT / path).read_text()
    historical = (ROOT / "docs/replication/delitos-claude-haiku.md").read_text()
    site = page("pages/delitos.qmd")
    comparison = site.split("{#codex-luna}", 1)[1].split("## A run with Claude", 1)[0]
    assert f"]({path})" in README and path in comparison
    assert "(pages/delitos.qmd#codex-luna)" in page("index.qmd")
    assert "complete: 1080/1080 pairs" in record
    assert "0.9444  [0.9194, 0.9667]" in record
    assert "macro-recall 0.8814  macro-F1 0.8472  (n=360)" in record
    row = "| Codex (`gpt-6-luna`) | 0.9444 [0.9194, 0.9667] | 0.8814 | 0.8472 | 0.0000 |"
    assert row in record and row in comparison
    for line in historical.splitlines():
        if line.startswith(("| Claude", "| Qwen")):
            assert line in record and line in comparison
    for body in (README, page("index.qmd")):
        for value in ("gpt-6-luna", "0.9444", "0.9194", "0.9667", "0.8814", "0.8472"):
            assert value in body
