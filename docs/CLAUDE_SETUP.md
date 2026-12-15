# Using Claude with ProspectAI

ProspectAI never needs an Anthropic API key. It works with your existing Claude
subscription in one of three modes. You choose the mode during onboarding and can change it
later.

> **Phase 1 status:** onboarding records your chosen mode and detects the Claude Code CLI.
> Research task generation and result import arrive in Phase 2. The workflow below is the
> design that Phase 2 will implement and test.

## Important limits for every mode

* **Usage limits.** Claude plans have usage allowances that reset over time and are shared
  across Claude chat, Claude Code and Cowork. Research tasks with web search are heavy, so
  a 30-prospect daily target may not fit in a smaller plan. ProspectAI shows what was
  requested and what was actually returned. It never retries until results look complete.
* **No paid extra usage.** ProspectAI never enables extra usage or API billing. If your
  allowance runs out, the run stops.
* **Remote processing.** Claude processes the task text and anything it reads on Anthropic's
  servers. ProspectAI keeps your data locally, but what you send to Claude leaves your
  computer. Task files include only the professional context a task needs (target roles,
  skills, countries), never your CV file or contact details.
* **Official access only.** No unofficial APIs, cookie extraction or reverse-engineered
  endpoints.

## Mode A: Claude Cowork

Cowork is a feature of the Claude desktop app. It can work with files in folders you grant
it. ProspectAI uses a **dedicated exchange folder** that is separate from its private data
folder, so Cowork never gets access to your database or CV.

1. Run `prospectai paths` and note the `exchange_root` folder.
2. In the Claude desktop app, open Cowork and give it access to **that folder only**.
3. In ProspectAI (Phase 2), click "Create research tasks". Task files appear in
   `<exchange>/tasks/`.
4. Ask Cowork to "Process the ProspectAI tasks in `tasks/` following `README.md`, and write
   one JSON result per task to `results/`."
5. In ProspectAI, click "Import results", or turn on folder watching. Results are validated
   against the schema. Items without source evidence are rejected.

Limitations:

* Cowork has **no programmable API**. ProspectAI cannot start, stop or check on a Cowork
  task. You start it.
* Scheduled tasks, where your plan offers them, run only while your computer is awake and
  the Claude desktop app is running. A missed schedule is not caught up automatically.
* Cowork's availability, plan requirements and features can change. Check Anthropic's
  current documentation.
* Claude Code subagent definitions shipped in this repository (Phase 2) are **not**
  executed inside Cowork automatically. Cowork follows the instructions in the exchange
  folder's `README.md` and task files instead.

## Mode B: Claude Code CLI (optional)

1. Install Claude Code following Anthropic's official instructions.
2. Run `claude` once and sign in with your **Claude subscription** (not an API key).
3. Check it: `claude auth status --text`. ProspectAI's Settings page shows the same
   status. It reads only whether you are signed in, the sign-in method and the plan type.
4. If `ANTHROPIC_API_KEY` is set in your environment, Claude Code would use API billing.
   ProspectAI removes this variable before starting the CLI and warns you in Settings.

How ProspectAI will call the CLI (Phase 2, flags to be checked against `claude --help` at
implementation time):

* non-interactive print mode with structured JSON output,
* a tool allowlist limited to web search, web fetch and writing inside the exchange
  `results/` folder,
* no shell, no access to the private data folder, no email tools,
* a turn limit and a wall-clock timeout per task,
* one task at a time, with the subscription's limits respected (no automatic retries
  when the allowance is used up).

## Mode C: Manual chat

Always available, with no setup.

1. In ProspectAI (Phase 2), open a research run and click "Copy prompt".
2. Paste it into a Claude chat that has web search turned on.
3. Copy Claude's JSON answer and paste it into ProspectAI, or save it as a `.json` file and
   upload it.
4. ProspectAI validates it exactly as in the other modes.
