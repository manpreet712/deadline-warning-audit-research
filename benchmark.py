"""DWA supplemental cold-process microbenchmark. Python 3.12, standard library."""
import argparse
import hashlib
import http.client
import json
import math
from pathlib import Path
import random
import re
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "worker.py"
WORKER_SHA = "ced41359ad498f3e1c9127708f7b966dc04f816e127f3106e1b526be3b1c0459"
IMAGE = "python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
BLOCK = hashlib.sha256(bytes(range(256)) * 256).hexdigest()
QUOTAS = (100, 150, 500, 1000)  # milli-CPU
ROUNDS = 30
SEED = 20261221
BUDGET_NS = 750_000_000
PORT = 18774
CLOCK = time.monotonic_ns
STAT_KEYS = ("usage_usec", "nr_periods", "nr_throttled", "throttled_usec")
STAGES = ("start_ns", "health_ns", "probe_ns", "total_ns", "stop_verify_ns")
SOURCES = ("benchmark.py", "test_benchmark.py", "worker.py", "PROTOCOL.md",
           ".github/workflows/cold-start.yml")


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def plan():
    rng = random.Random(SEED)
    result = []
    for block in range(1, ROUNDS + 1):
        order = list(QUOTAS)
        rng.shuffle(order)
        result.extend((block, pos, q) for pos, q in enumerate(order, 1))
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def provenance():
    check(digest(WORKER) == WORKER_SHA, "worker source changed")
    return {"schema": "dwa-cold-v1", "image": IMAGE, "seed": SEED,
            "budget_ns": BUDGET_NS, "rounds": ROUNDS, "quotas_mcpu": list(QUOTAS),
            "order": [list(x) for x in plan()],
            "sources": {name: digest(ROOT / name) for name in SOURCES}}


def docker(*args, timeout=8):
    # Do not log Docker stderr, host-specific paths or container identifiers.
    try:
        done = subprocess.run(["docker", *args], capture_output=True, text=True,
                              timeout=timeout, check=True)
        return done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("docker " + args[0] + " failed") from None


def request(path, limit):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=limit)
    try:
        conn.request("GET", path, headers={"Connection": "close", "Host": "localhost"})
        r = conn.getresponse()
        check(r.status == 200 and 0 < int(r.getheader("Content-Length", "0")) <= 1024,
              "unexpected worker response")
        return json.loads(r.read())
    finally:
        conn.close()


def probe():
    for prior in range(300):
        try:
            ready = request("/ready", 0.50)
            break
        except (OSError, http.client.IncompleteRead, http.client.RemoteDisconnected):
            time.sleep(0.015)
    else:
        raise TimeoutError("health check exhausted")
    h = CLOCK()
    receipt = request("/cold/300/64", 8)
    stop = CLOCK()
    return ready, receipt, prior, h, stop


def parse_stats(raw):
    values = dict(line.split() for line in raw.splitlines())
    return {k: int(values[k]) for k in STAT_KEYS}


def read_stats(pid, ident):
    # Never use docker exec, which could increase the worker's CPU counters.
    try:
        group = next(s[3:] for s in Path(f"/proc/{pid}/cgroup").read_text().splitlines()
                     if s.startswith("0::/"))
        top = Path("/sys/fs/cgroup")
        path = (top / group.lstrip("/")).resolve(strict=True)
        if path.is_relative_to(top) and path.name in (ident, f"docker-{ident}.scope"):
            return parse_stats((path / "cpu.stat").read_text())
    except (OSError, KeyError, ValueError, StopIteration):
        pass
    return None


def inspect(ident):
    return docker("inspect", "--format",
                  "{{.State.Status}} {{.State.Running}} {{.State.Pid}} {{.RestartCount}}",
                  ident).split()


def trial(block, position, quota):
    # Each container is created exactly once outside the measured interval.
    ident = docker("create", "--init", "--pull=never", f"--cpus={quota / 1000:.3f}",
                   "--memory=192m", "--pids-limit=32", "--read-only", "--user=65534:65534",
                   "--cap-drop=ALL", "--security-opt=no-new-privileges",
                   "--publish", f"127.0.0.1:{PORT}:8080",
                   "--volume", f"{WORKER}:/worker.py:ro", IMAGE, "python", "-I", "-B", "/worker.py")
    check(re.fullmatch("[a-f0-9]{64}", ident), "unexpected create result")
    try:
        check(inspect(ident) == ["created", "false", "0", "0"], "unexpected initial state")
        start = CLOCK()
        reply = docker("start", ident)
        started = CLOCK()
        ready, work, retries, healthy, end = probe()
        check(reply == ident, "start receipt mismatch")
        check(ready == dict(quota=f"{quota * 100} 100000", block=BLOCK, completed=0),
              "quota, worker or initial count mismatch")
        check(work == dict(episode="cold", slot=300, units=64, cpu_ns=work["cpu_ns"],
                           serial=1, block=BLOCK), "work probe mismatch")
        state, running, pid, restarts = inspect(ident)
        check((state, running, restarts) == ("running", "true", "0") and int(pid) > 0,
              "worker not running or restarted")
        counters = read_stats(int(pid), ident)
        stopping = CLOCK()
        check(docker("stop", "-t", "2", ident) == ident, "stop receipt mismatch")
        check(inspect(ident) == ["exited", "false", "0", "0"], "unverified stop")
        stopped = CLOCK()
        return dict(round=block, position=position, quota_mcpu=quota,
                    cpu_max=ready["quota"], probe_cpu_ns=work["cpu_ns"],
                    health_retries=retries, start_ns=started-start, health_ns=healthy-started,
                    probe_ns=end-healthy, total_ns=end-start, stop_verify_ns=stopped-stopping,
                    cpu_stat=counters, stopped=True)
    finally:
        docker("rm", "-f", ident)


def summarize(rows):
    check(len(rows) == len(plan()), "incomplete run")
    for row, expected in zip(rows, plan()):
        check(set(row) == {"round", "position", "quota_mcpu", "cpu_max", "probe_cpu_ns",
                           "health_retries", "cpu_stat", "stopped", *STAGES},
              "unexpected result schema")
        check((row["round"], row["position"], row["quota_mcpu"]) == expected,
              "schedule mismatch")
        check(row["cpu_max"] == f"{expected[2] * 100} 100000", "quota mismatch")
        check(row["stopped"] is True, "unverified shutdown")
        check(all(type(row[k]) is int and row[k] > 0 for k in (*STAGES, "probe_cpu_ns")),
              "nonpositive interval")
        check(type(row["health_retries"]) is int and 0 <= row["health_retries"] < 300,
              "invalid poll count")
        check(row["total_ns"] == sum(row[k] for k in STAGES[:3]), "timing decomposition")
        c = row["cpu_stat"]
        if c is not None:
            check(set(c) == set(STAT_KEYS) and all(type(v) is int and v >= 0 for v in c.values()),
                  "invalid cgroup counters")
    result = {}
    for q in QUOTAS:
        group = [r for r in rows if r["quota_mcpu"] == q]
        counters = [r["cpu_stat"] for r in group if r["cpu_stat"] is not None]
        def series(field):
            ordered = sorted(r[field] for r in group)
            return {"median": statistics.median(ordered),
                    "p95": ordered[math.ceil(.95 * len(ordered))-1],
                    "max": ordered[-1]}
        result[str(q)] = {
            "n": len(group), "within_750ms": sum(r["total_ns"] <= BUDGET_NS for r in group),
            "p95_pass": series("total_ns")["p95"] <= BUDGET_NS,
            "timings_ns": {key: series(key) for key in (*STAGES, "probe_cpu_ns")},
            "cgroup_observed": len(counters),
            "starts_throttled": sum(c["nr_throttled"] > 0 for c in counters) if counters else None,
            "counter_sums": {key: sum(c[key] for c in counters) for key in STAT_KEYS} if counters else None}
    return result


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"


def cgroup_v2():
    return sys.platform == "linux" and Path("/sys/fs/cgroup/cgroup.controllers").is_file()


def collect(out):
    check(cgroup_v2(),
          "Linux with cgroup v2 is required")
    out.mkdir(exist_ok=False)
    lock = provenance()
    docker("image", "inspect", "--format", "{{.Id}}", IMAGE)
    (out / "plan.json").write_text(encode(lock))
    print("Plan SHA-256", digest(out / "plan.json"), flush=True)
    rows = []
    with (out / "starts.jsonl").open("x") as output:
        for block, pos, q in plan():
            row = trial(block, pos, q)
            output.write(encode(row))
            output.flush()
            rows.append(row)
            if pos == 4:
                print("Complete block", block, flush=True)
    check(provenance() == lock, "source change during run")
    summary = summarize(rows)
    (out / "summary.json").write_text(encode(summary))
    (out / "SHA256SUMS").write_text("".join(
        f"{digest(out/name)}  {name}\n" for name in ("plan.json", "starts.jsonl", "summary.json")))
    print(json.dumps(summary, indent=2))


def verify(out):
    expected = "".join(f"{digest(out/name)}  {name}\n"
                       for name in ("plan.json", "starts.jsonl", "summary.json"))
    check((out/"SHA256SUMS").read_text() == expected, "manifest mismatch")
    check((out/"plan.json").read_text() == encode(provenance()), "protocol mismatch")
    rows = [json.loads(line) for line in (out/"starts.jsonl").read_text().splitlines()]
    check(encode(summarize(rows)) == (out/"summary.json").read_text(), "summary mismatch")
    print("Verified all", len(rows), "scheduled starts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("collect", "verify"))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    (verify if args.mode == "verify" else collect)(args.out)
