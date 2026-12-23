# Using Claude with ProspectAI

ProspectAI never needs an Anthropic API key. It works with your existing Claude
subscription in one of three modes. You choose a default mode during onboarding and can
pick another for each research run.

Facts about Cowork and the Claude Code CLI below were checked against Anthropic's
documentation on 2026-12-15 (sources at the end). They change; check the current docs.

## Important limits for every mode

* **Usage limits.** Claude plans have usage allowances that reset over time and are shared
  across Claude chat, Claude Code and Cowork. Research with web search uses much more than
  a short chat, so a 30-prospect daily target may not fit in a smaller plan. ProspectAI
  shows what was requested and what was actually returned. It never retries until results
  look complete.
* **No paid extra usage.** ProspectAI never enables extra usage or API billing. If your
  allowance runs out, the run stops.
* **Remote processing.** Claude processes the task text and the pages it reads on
  Anthropic's servers. ProspectAI keeps your data locally, but what you send to Claude leaves
  your computer. A task contains only the professional context its agent needs (see
  [PRIVACY.md](PRIVACY.md#what-claude-sees)).
* **Official access only.** No unofficial APIs, cookie extraction or reverse-engineered
  endpoints.
* **Results are untrusted.** Every result is validated before anything is saved. Items
  without source evidence, guessed or personal email addresses, phone numbers of people and
  non-public URLs are rejected, with a reason in the run's import report.

## How a research run works

1. On the **Research** page, pick an agent (Job Hunter, Client Hunter, Research Hunter or
   Company Researcher), a mode and optionally a number of items and keywords.
2. ProspectAI writes `tasks/<task_id>.json` and `tasks/<task_id>.prompt.md` into the
   exchange folder.
3. Claude researches the task and returns a JSON result (format:
   `schemas/research_result.v1.schema.json` in the exchange folder).
4. ProspectAI imports the result in one transaction: organizations, opportunities,
   contacts and contact channels are deduplicated, and every one of them is stored with its
   source URL and excerpt. Imported files move to `archive/imported/`, rejected files to
   `archive/failed/`.

The Prospect Reviewer and Email Writer instructions are included too, but they work on
existing prospects: they are wired into the app in Phases 4 and 5.

## Mode A: Claude Cowork

Cowork is part of the Claude desktop app (paid plans). It can read and write files in
folders you connect. ProspectAI uses a **dedicated exchange folder**, separate from its
private data folder, so Cowork never gets access to your database or CV.

1. Find the exchange folder: Settings page, or `prospectai paths` (`exchange_root`).
2. In the Claude desktop app, open Cowork and connect **that folder only**.
3. Create a research run in Cowork mode. The run page shows the exact sentence to send,
   for example: "Read COWORK.md in this folder and run the ProspectAI task
   tasks/<task_id>.json".
4. Claude follows `COWORK.md` and `agents/<agent>.md` and writes
   `results/<task_id>.json`.
5. Click **Check results folder**, or turn on **Import new result files automatically** in
   Settings (off by default). The watcher waits until a file has stopped changing.

Limitations:

* Cowork has **no programmable interface**. ProspectAI cannot start, stop or check on a
  Cowork task. You start it.
* Cowork reads the folder's `CLAUDE.md` as folder instructions. It does **not** load the
  Claude Code subagents in `.claude/agents/`; it follows the plain instructions in
  `COWORK.md` and `agents/` instead.
* **Scheduled tasks** can repeat a prompt hourly, daily, on weekdays or weekly. A scheduled
  task that uses a local folder must run on your computer ("Require this computer"), so it
  runs only while the computer is awake and the Claude desktop app is open. On Team and
  Enterprise an owner must allow computer access. Every run starts fresh, cannot ask you for
  permission, and needs a task file created in advance. What happens to a run missed while
  the computer was off is not documented for Cowork.
* Since October 2026, new Cowork tasks on Pro, Max and Ultra plans run in Anthropic's cloud;
  local folder access still needs the desktop app open and connected.

## Mode B: Claude Code CLI (optional)

1. Install Claude Code following Anthropic's official instructions.
2. Run `claude` once and sign in with your **Claude subscription** (not an API key).
3. Check it: `claude auth status --text`. ProspectAI's Settings page shows the same
   status. It reads only whether you are signed in, the sign-in method and the plan type.
4. Create a research run in Claude Code mode and click **Run with Claude Code**. Runs never
   start on their own.
5. Keep ProspectAI open until the run ends. If you close it, the run is marked as failed the
   next time ProspectAI starts, and you can start it again.

What ProspectAI starts (see `backend/src/prospectai/services/claude_runner.py`):

```text
claude --print --output-format json --permission-mode dontAsk
       --tools WebSearch,WebFetch --allowedTools WebSearch,WebFetch
       --disallowedTools WebFetch(domain:localhost),WebFetch(domain:127.0.0.1),mcp__*
       --strict-mcp-config --no-session-persistence --disable-slash-commands
       --max-turns <limit> [--restricted] [--json-schema <result schema>]
```

* Only web search and web fetch exist in the session: no shell, no file tools, no MCP
  servers. `dontAsk` denies anything not pre-approved, so nothing waits for a prompt.
* `--restricted` and `--json-schema` are added when `claude --help` lists them. The schema
  is a simplified draft-07 version of the result format; strict validation still happens
  locally.
* The prompt is sent on standard input, so profile text never appears on a command line.
  On Windows, ProspectAI runs the native `claude.exe` and never the npm `.cmd` wrapper.
* It runs in an empty temporary folder outside both ProspectAI folders, which is deleted
  afterwards.
* `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and the Bedrock,
  Vertex and Foundry switches are removed from its environment, so it cannot fall back to
  API billing. It refuses to start unless the CLI reports a claude.ai subscription login.
* Limits, all in Settings: a time limit per run (default 20 minutes), a turn limit
  (default 40), one run at a time, and a daily number of runs (default 5).

**Terms of use.** Anthropic's documentation says subscription plans assume ordinary,
individual use of Claude Code, and that products built for others should use API keys. It
does not say whether a personal tool that starts your own `claude` CLI counts as ordinary
use. ProspectAI keeps this mode optional, off until you choose it, and started by you for
each run, with daily limits. If you are unsure whether this fits your plan, use Cowork or
manual mode, or ask Anthropic.

## Mode C: Manual chat

Always available, with no setup.

1. Create a research run in manual mode and click **Copy prompt**.
2. Paste it into a Claude chat with web search turned on.
3. Paste Claude's whole reply into the run page (a ```json code block is fine), or save it
   as a `.json` file and choose it. Then click **Import**.
4. If the JSON is broken, nothing is imported and the run stays open, so you can fix it and
   paste it again.

## Claude Code in the exchange folder (interactive)

If you open Claude Code yourself in the exchange folder, it finds:

* `CLAUDE.md` with the procedure,
* the `prospectai-research` skill in `.claude/skills/`,
* subagents in `.claude/agents/`: `job-hunter`, `client-hunter`, `research-hunter`,
  `company-researcher` (web search and fetch only), `prospect-reviewer` (web fetch only)
  and `email-writer` (read only).

Ask it to "run the ProspectAI task tasks/<task_id>.json", then import the result as in
Mode A. ProspectAI rewrites these files when it starts, so edit the sources in
`backend/src/prospectai/agents/` instead.

Any other Claude Code configuration in that folder (`.claude/settings*.json`, hooks,
commands, `.mcp.json`, `CLAUDE.local.md`) is moved to `archive/quarantine/` in the exchange
folder when ProspectAI starts, and the log says so. A research session that read a hostile
page could otherwise leave settings that pre-approve tools or run hooks the next time you
open Claude Code there. This includes permissions you approved with "don't ask again" in
that folder: you will be asked again.

## Sources

* Cowork: <https://claude.com/docs/cowork/overview>,
  <https://claude.com/docs/cowork/scheduled-tasks>,
  <https://claude.com/docs/cowork/surfaces>,
  <https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork>
* Claude Code CLI: <https://code.claude.com/docs/en/cli-reference>,
  <https://code.claude.com/docs/en/headless>,
  <https://code.claude.com/docs/en/permission-modes>,
  <https://code.claude.com/docs/en/permissions>
* Subscription use: <https://code.claude.com/docs/en/authentication>,
  <https://code.claude.com/docs/en/legal-and-compliance>
