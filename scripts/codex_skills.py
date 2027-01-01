#!/usr/bin/env python3
"""Generate the tracked Codex skills from commands/*.md, or check for drift."""
import argparse
from pathlib import Path
import re
import sys

from opencode_commands import COMMANDS, split

SKILLS = COMMANDS.parent / "codex" / "skills"

GUIDANCE = """Run from the user's project directory without changing directories.
Before each shell invocation, set SKILL to the safely quoted absolute path of
this SKILL.md and run the following setup in the same shell:

```sh
ROOT=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve().parents[3])' "$SKILL") || exit 1
test -f "$ROOT/text_judge/__main__.py" || exit 1
```

If verification fails, stop and report the installation problem.
ARGS means the arguments after the skill name. Preserve flags and quote each
value separately. Never evaluate user input as shell code. Omit absent optional
arguments. Ask for missing required inputs before running the command.
Group each round of questions in one numbered message and wait for the user's
reply before continuing. Never infer approval from silence or a default.
"""

GATES = {
    "classify": """Before predict or start, summarize the input, rubric, output and execution
mode. Wait for explicit confirmation of the full run. Stop if declined.
Resume only within the confirmed scope.""",
    "label": """If FILE is missing, ask for it and wait. Pilot approval is separate from
full-run approval. Only start after explicit confirmation at step 6. Stop if
declined. For a running or waiting job, check status only and never start a
duplicate. For partial results without an active job, confirm before resuming.""",
    "status": "Only stop a job on explicit request. Never start or resume a job here.",
}


def render(path):
    source = path.read_text(encoding="utf-8")
    description, body = split(source, path)
    hint = re.search(r'^argument-hint: "(.*)"$', source, re.M)[1]
    name = "text-judge-" + path.stem
    body = re.sub(r' *If `\$\{CLAUDE_PLUGIN_ROOT\}` is not expanded .*?installed-plugins/`\.', '', body)
    body = body.replace('${CLAUDE_PLUGIN_ROOT}', '$ROOT').replace('$ARGUMENTS', 'ARGS')
    body = body.replace('/text-judge:', '$text-judge-')
    body = body.replace('commands/define.md', '$ROOT/codex/skills/text-judge-define/SKILL.md')
    body = body.replace(' (`ask_user` in Copilot CLI, `question` in opencode)', '')
    body = body.replace('`AskUserQuestion` call', 'numbered message')
    body = body.replace('Make one numbered message', 'Send one numbered message')
    body = body.replace('Make **one** numbered message', 'Send **one** numbered message')
    body = body.replace('make a third numbered message', 'send a third numbered message')
    body = body.replace('Ask exactly **one** numbered message', 'Send **one** numbered message')
    body = body.replace('make one numbered message', 'send one numbered message')
    header = f"---\nname: {name}\n{description}\n---\n\nUsage: `${name} {hint}`\n\n"
    gate = GATES.get(path.stem, "")
    return header + GUIDANCE + (f"\n{gate}\n" if gate else "") + "\n" + body


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report drift without writing")
    args = parser.parse_args()
    expected = {SKILLS / ("text-judge-" + p.stem) / "SKILL.md": render(p).encode()
                for p in sorted(COMMANDS.glob("*.md"))}
    errors = []
    for path, content in expected.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        if args.check:
            errors.append(f"stale or missing: {path}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    for path in sorted(set(SKILLS.rglob("SKILL.md")) - expected.keys()):
        errors.append(f"unexpected skill: {path}")
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
