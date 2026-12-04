# Original native Yoga6 child stderr / missing continuation diagnosis

On 4 December 2026, the physical Yoga6 scheduled task
MicroGen_AI_Web_Yoga6_LongHorizon_Autonomous_v12 returned last RC 1
despite a MERGE rc=0 status. The original scheduler log had no
CONTINUATION entries, and the live script used ErrorActionPreference Stop
while collecting native child process stderr into a PowerShell array.

An isolated native PowerShell 5.1 child was made to write diagnostic
stderr and exit 9; the original capture pattern threw a terminating
RemoteException before the line that records the exit code and output.

The reviewed resolution scopes ErrorActionPreference Continue only around
native child capture, immediately restores the original Stop policy,
preserves the actual exit code (including failure) and records combined
output to the original owner log. This is not permission to retry an
uncertain Codex or GitHub request; it is a logging and control-flow repair.

Required: physical Windows regression test, historical failure
reproduction, executable registry rule, pin-graph refresh, exact-head
protected Windows CI, verified main merge and guarded owner-machine
installation. A log receipt is not an accepted science milestone.
