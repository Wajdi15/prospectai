# ProspectAI exchange folder

This folder is shared between ProspectAI and Claude. ProspectAI writes research tasks to
`tasks/`; Claude writes results to `results/`. The user's private ProspectAI data is
stored elsewhere and must not be looked for.

To run a task, use the `prospectai-research` skill, or delegate the research to the
subagent that matches the task's `agent` (`job-hunter`, `client-hunter`,
`research-hunter`, `startup-hunter`, `professor-hunter`, `company-researcher`) and write its
JSON to `results/<task_id>.json` yourself.

