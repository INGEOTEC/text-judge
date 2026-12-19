---
description: Check on a background labelling job (progress, time left, what to do if it stopped)
argument-hint: "[JOB]"
---

Report on the background jobs started with `start`. You never label texts yourself.

Every command below runs from the user's current directory (do not `cd`). `CLI` stands for `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m text_judge`. If `${CLAUDE_PLUGIN_ROOT}` is not expanded (Copilot CLI does not expand it in commands), use the plugin directory instead: the one that contains `text_judge/__main__.py`, for example under `~/.copilot/installed-plugins/`.

1. Run `CLI status $ARGUMENTS` and read the output. Without a job id it lists every job, newest first, one line each: `<id>  <status>  <done>/<total> pairs  <out>`. With an id it shows every field and the last lines of the log.

2. Report it in plain words:
   - the state: `running`, `waiting`, `complete`, `failed`, `stopped`, or `died` (the process is gone without finishing, for example after a reboot);
   - the progress (pairs done of the total) and the estimated time left, when it is known;
   - for `waiting`: why (a rate limit or a call limit, from the last exit code: 3 and 4 wait 10 minutes, 5 waits 30 minutes) and until when (`next attempt at`). The job continues by itself; nothing needs to be done;
   - for `failed` or `died`: show the last log lines and say that running `CLI start` again with the same `predict` arguments resumes where it stopped, because the results file keeps everything already labelled;
   - for `complete`: say the results file is ready and offer `report` or `export`.

3. To stop a job: `CLI stop JOB`. The job runs while the computer is on; if it sleeps, the job pauses and continues when it wakes.

4. If the output says `error:`, show it. Never label texts yourself and never read the results file into this conversation.
