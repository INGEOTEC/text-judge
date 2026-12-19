// text-judge for opencode: the commands as /text-judge/<name>, from the same
// commands/*.md as Claude Code and GitHub Copilot CLI.
//
// Plain JavaScript on purpose: no TypeScript, no dependency (not even the
// plugin package of opencode), no build step; only Node's own modules.  No
// decision is made here: this file spawns scripts/opencode_commands.py, which
// renders the commands (frontmatter reduced to the description,
// ${CLAUDE_PLUGIN_ROOT} replaced by this package's directory, a note prepended;
// the same function that scripts/install_opencode.py uses for the plain files),
// and registers what it prints.  Modelled on bib-curator's plugin, without hooks:
// text-judge's commands are short and interactive.
//
// opencode unpacks the whole repository (`opencode plugin add
// git+https://github.com/INGEOTEC/text-judge`), so scripts/ and commands/ are one
// level above this file.  The commands run `PYTHONPATH=<root> python3 -m
// text_judge ...`, so `python3` must be on the PATH of the opencode server (whose
// environment is not the terminal's).
//
// The other way to install, `python3 scripts/install_opencode.py`, writes the same
// commands as plain files in opencode's commands/text-judge/ directory.  When that
// directory exists this plugin registers nothing, or every command would appear
// twice.
import { spawnSync } from "node:child_process"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const RENDER = path.join(ROOT, "scripts", "opencode_commands.py")
const RENDER_TIMEOUT_MS = 30000
const PREFIX = "text-judge"

let warned = false

function say(message) {
  console.error(`text-judge: ${message}`)
}

// The directory of opencode's configuration, as opencode finds it.
function configDirectory() {
  const base = process.env.XDG_CONFIG_HOME || path.join(os.homedir(), ".config")
  return path.join(base, "opencode")
}

// [{name, description, body}] for the commands, rendered by Python.
function renderCommands() {
  const done = spawnSync("python3", [RENDER, "list", "--root", ROOT], {
    encoding: "utf8",
    timeout: RENDER_TIMEOUT_MS,
  })
  if (done.error) throw done.error
  if (done.status !== 0) throw new Error(`${RENDER} failed: ${(done.stderr || "").trim()}`)
  return JSON.parse(done.stdout)
}

// $ARGUMENTS replaced everywhere; a body with none gets the text after a blank
// line, as opencode does for a command file.
function withArguments(body, args) {
  if (body.includes("$ARGUMENTS")) return body.split("$ARGUMENTS").join(args)
  return args.trim() ? `${body}\n\n${args}` : body
}

async function register(ctx) {
  const plain = path.join(configDirectory(), "commands", PREFIX)
  if (fs.existsSync(plain)) {
    if (!warned) {
      warned = true
      say(
        `${plain} exists (installed by scripts/install_opencode.py), so the plugin registers no command. ` +
          "To use the plugin instead, run python3 scripts/install_opencode.py --uninstall and start a new session.",
      )
    }
    return
  }
  const commands = renderCommands()
  await ctx.command.transform((editor) => {
    for (const command of commands) {
      editor.add({
        name: `${PREFIX}/${command.name}`,
        description: command.description,
        execute: async ({ sessionID, prompt, delivery }) => {
          const args = prompt && typeof prompt.text === "string" ? prompt.text : ""
          const text = withArguments(command.body, args)
          await ctx.session.prompt({ ...prompt, sessionID, text, delivery })
        },
      })
    }
  })
}

export default {
  id: PREFIX,
  async setup(ctx) {
    try {
      await register(ctx)
    } catch (error) {
      // The plugin must never keep opencode from starting.
      say(`the plugin could not set itself up: ${error && error.message ? error.message : error}`)
    }
    return () => {}
  },
}
