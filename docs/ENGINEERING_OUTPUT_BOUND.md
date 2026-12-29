# Engineering test execution output bound

The test capability previously read all child stdout and stderr into parent memory
with communicate(), only slicing the final strings after completion. The
qualification now uses a POSIX selector and one 1 MiB combined byte ceiling
for the two streams, retaining only 2,000 bytes per stream. The byte which
proves overflow is the only permitted additional observation. Output overflow
returns sandbox_limit_exceeded/output_limit_exceeded, executed=true,
verified=false. Timeout also remains unverified. The process group is signalled
even after its leader exits; parent reaping and pipe closure are explicitly checked.
The caller does not get stdin or inherited nonstandard file descriptors.

Four direct benign-process regressions exercise small output, combined overflow,
bounded tails and inherited-pipe timeout. The native capability test exercises
overflow through the real isolated service. Non-POSIX hosts fail closed for
unsupported capture. The existing mandatory Bwrap gate remains mandatory.

This change does not claim an aggregate CPU, process, filesystem or memory
quota, or prove cleanup of descendants which escape a process group in a
non-isolated fallback. Bwrap network/PID isolation remains a separate gate.
