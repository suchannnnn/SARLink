"""
run_bots.py - start several bots, each as its OWN operating-system process,
and control them live during the demo.

    python run_bots.py NODE-03 NODE-04 NODE-05 NODE-06      (Laptop A)
    python run_bots.py NODE-07 NODE-08 NODE-09 NODE-10      (Laptop B)

Then type commands while it runs:
    list                 show each bot and whether it is running
    stop NODE-05         kill one bot  -> it goes Offline on the dashboard
    start NODE-05        start it again -> NodeReconnected
    quit                 stop everything
Extra arguments after "--" are passed to every bot, e.g.  -- --speed 5
"""
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
procs: dict[str, subprocess.Popen] = {}
extra: list[str] = []


def pump(node: str, p: subprocess.Popen) -> None:
    for line in p.stdout:
        print(line.rstrip(), flush=True)
    print(f"[{datetime.now():%H:%M:%S}] {node}: process ended (exit code {p.wait()})", flush=True)


def start(node: str) -> None:
    if node in procs and procs[node].poll() is None:
        print(f"{node} is already running")
        return
    p = subprocess.Popen([sys.executable, "-u", str(HERE / "bot.py"), "--node", node, *extra],
                         cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    procs[node] = p
    threading.Thread(target=pump, args=(node, p), daemon=True).start()
    print(f"started {node} (pid {p.pid})")


def stop(node: str) -> None:
    p = procs.get(node)
    if p and p.poll() is None:
        p.terminate()
        print(f"stopped {node} - watch it turn Stale, then Offline on the Node Monitor")
    else:
        print(f"{node} is not running")


def main() -> None:
    args = sys.argv[1:]
    if "--" in args:
        i = args.index("--")
        args, extra[:] = args[:i], args[i + 1:]
    nodes = args or [f"NODE-{i:02d}" for i in range(3, 11)]
    for n in nodes:
        start(n)
    print("commands: list | stop NODE-xx | start NODE-xx | quit")
    try:
        for line in sys.stdin:
            cmd = line.strip().split()
            if not cmd:
                continue
            if cmd[0] == "list":
                for n, p in sorted(procs.items()):
                    print(f"  {n}: {'running' if p.poll() is None else 'stopped'} (pid {p.pid})")
            elif cmd[0] in ("stop", "start") and len(cmd) == 2:
                (stop if cmd[0] == "stop" else start)(cmd[1].upper())
            elif cmd[0] in ("quit", "exit"):
                break
            else:
                print("commands: list | stop NODE-xx | start NODE-xx | quit")
    except KeyboardInterrupt:
        pass
    for n in list(procs):
        stop(n)


if __name__ == "__main__":
    main()
