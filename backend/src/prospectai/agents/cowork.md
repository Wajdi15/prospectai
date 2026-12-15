# Running ProspectAI research tasks in Claude Cowork

ProspectAI cannot start Cowork for you: Cowork has no programmable interface. You start
each task in Cowork yourself, Claude writes a result file into this folder, and
ProspectAI imports it.

## One-time setup

1. Open the Claude desktop app and switch to Cowork.
2. When Cowork asks which folder it may use, choose this folder (the ProspectAI exchange
   folder) and nothing else. Never give Cowork the ProspectAI data folder: it holds your
   database and your CV.

## Run a task

1. In ProspectAI, open Research and create a run in Cowork mode. A task file appears in
   `tasks/`.
2. In Cowork, send: "Read COWORK.md in this folder and run the ProspectAI task
   tasks/<task_id>.json" (ProspectAI shows the exact sentence).
3. Claude researches the web and writes `results/<task_id>.json`.
4. In ProspectAI, click "Check results folder", or turn on the results watcher in
   Settings. Imported files move to `archive/`.

## Scheduled tasks

Cowork can run a saved prompt hourly, daily, on weekdays or weekly. Before you rely on it:

* A scheduled task that uses this folder must run on your computer ("Require this
  computer"). It runs only while the computer is awake and the Claude desktop app is
  open. On Team and Enterprise plans an owner must allow computer access.
* Every run starts fresh, so the prompt must say everything, for example: "Read
  COWORK.md in this folder and run the oldest task in tasks/ that has no file with the
  same name in results/ or archive/."
* A scheduled run cannot ask you for permission. Pages it is not allowed to open are
  skipped.
* Each run still needs a task file. Create a few runs in ProspectAI in advance.
* Scheduled runs use your plan's usage like any other Cowork task. Web research uses
  more than a short chat.
* What happens to a run missed while the computer was off is not documented for Cowork.

## Instructions for Claude

You are working in the ProspectAI exchange folder. Follow the procedure below.

