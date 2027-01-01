---
name: text-judge-status
description: Check on a background labelling job (progress, time left, what to do if it stopped)
---

Usage: `$text-judge-status [JOB]`

Run from the user's project directory without changing directories.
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

Only stop a job on explicit request. Never start or resume a job here.

Report on the background jobs started with `start`. You never label texts yourself.

Every command below runs from the user's current directory (do not `cd`). `CLI` stands for `PYTHONPATH="$ROOT" python3 -m text_judge`.

1. Run `CLI status ARGS` and read the output. Without a job id it lists every job, newest first, one line each: `<id>  <status>  <done>/<total> pairs  <out>`. With an id it shows every field and the last lines of the log.

2. Report it in plain words:
   - the state: `running`, `waiting`, `complete`, `failed`, `stopped`, or `died` (the process is gone without finishing, for example after a reboot);
   - the progress (pairs done of the total) and the estimated time left, when it is known;
   - for `waiting`: why (a rate limit or a call limit, from the last exit code: 3 and 4 wait 10 minutes, 5 waits 30 minutes) and until when (`next attempt at`). The job continues by itself; nothing needs to be done;
   - for `failed` or `died`: show the last log lines and say that running `CLI start` again with the same `predict` arguments resumes where it stopped, because the results file keeps everything already labelled;
   - for `complete`: say the results file is ready and offer `report` or `export`.

3. To stop a job: `CLI stop JOB`. The job runs while the computer is on; if it sleeps, the job pauses and continues when it wakes.

4. If the output says `error:`, show it. Never label texts yourself and never read the results file into this conversation.
