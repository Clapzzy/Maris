# hk job fixtures

`systemd-run` records its arguments and exits without running a job or contacting
systemd. Tests copy it to a temporary PATH and make that copy executable.
Expected arguments come directly from task 023: a user scope named for the job,
MemoryMax from hk.toml or --mem, and MemorySwapMax=2G.

`systemctl` records a show request and emits the requested Result. The OOM case
uses systemd's `Result=oom-kill` value specified in the task.

`supervisor-cases.json` lists hand-selected child exits and expected restart
counts/backoff, preserving existing hk semantics: restart after success or failure
when requested, but stop after an executable cannot be launched (exit 127).
