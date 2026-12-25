"""Memory cap for every pipeline job (2026-12-15: a 203-district search plus a geometry check filled RAM and swap and
stalled the whole machine). Importing this module (states.py and paths.py do) restarts the script inside the systemd
user slice mander.slice, whose cap (~/.config/systemd/user/mander.slice: 8 GB, no swap) is shared by all jobs running
at once, dev-server merges included. A job that goes over is killed whole, workers too, with exit code 137; the rest of
the machine is untouched. Other commands: pipeline/limited.sh <command ...>.

Code piped in or given with -c can't be restarted, so it gets a per-process cap instead (MemoryError when over).
Without systemd (other machines) scripts run uncapped, with a warning.
"""
import os
import shutil
import sys

MEMORY_GB = 8  # (keep equal to MemoryMax in mander.slice)


def _capped():
    try:
        return "mander.slice" in open("/proc/self/cgroup").read()
    except OSError:
        return False


def apply():
    if _capped() or sys.platform != "linux":
        return
    script = getattr(sys.modules.get("__main__"), "__file__", None)
    if not script or not os.path.isfile(script):  # (python - or -c)
        import resource
        hard = resource.getrlimit(resource.RLIMIT_DATA)[1]
        resource.setrlimit(resource.RLIMIT_DATA, (MEMORY_GB * 1024 ** 3, hard))
        return
    run = shutil.which("systemd-run")
    if not run or not os.path.isdir("/run/systemd/system"):
        print("warning: no systemd here, running without the memory cap", file=sys.stderr, flush=True)
        return
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")  # (cron and the like)
    sys.stdout.flush()
    os.execv(run, [run, "--user", "--scope", "--quiet", "--collect", "--slice=mander.slice", "-p", f"MemoryMax={MEMORY_GB}G",
                   "-p", "MemorySwapMax=0", "-p", "OOMPolicy=kill", "--", sys.executable, *sys.orig_argv[1:]])


apply()


def workers():
    """Parallel workers for the searches: MANDER_WORKERS if set (big chambers under the memory cap), else every thread."""
    return max(1, int(os.environ.get("MANDER_WORKERS") or os.cpu_count() or 1))
