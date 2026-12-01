#!/usr/bin/env python3
"""Resource checks and audited adaptations for the optional Debian lite runner."""
import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
from pathlib import Path

PINS = {
    "ip": ("IPQuality", "625a7750e34ab10f5f70c9f806e654f6d066ad9a", "ip.sh",
           "5dd9e105cbf39bcbcf4143339ae9c2a6335a123690135097847e8b39b9c2a8ea"),
    "net": ("NetQuality", "709e7670e9b2c8be7fa6cfbfb1d606c789dd5ad9", "net.sh",
            "6c40fe1ae40d969255cb63075c94882733b82ba43831341eb1aadeea7b1fbfcd"),
}


def check_resources(free_bytes, available_kib, *, reserve_mib=256, work_mib=192):
    if free_bytes < (reserve_mib + work_mib) * 1024 ** 2:
        raise ValueError(f"Need {reserve_mib + work_mib} MiB free disk, including "
                         f"a {reserve_mib} MiB system reserve; have {free_bytes // 1024 ** 2} MiB")
    if available_kib < 288 * 1024:
        raise ValueError("Need at least 288 MiB available RAM to protect running services")


def patch_script(text, kind):
    """Only patch reviewed scheduling and the skipped-IPv6 exit status."""
    if kind == "ip":
        old = 'check_dnsbl "$IP" 50'
        if text.count(old) != 1:
            raise ValueError("IPQuality scheduling changed; review required")
        text = text.replace(old, 'check_dnsbl "$IP" "${NQ_MAX_THREADS:-2}"')
        function = "check_IP"
    elif kind == "net":
        text, count = re.subn(r"local max_threads=\d+\n",
                              'local max_threads=${NQ_MAX_THREADS:-2}\n', text)
        if count != 4:
            raise ValueError("NetQuality scheduling changed; review required")
        for old, new in [
            ("declare ping_test_count=10", 'declare ping_test_count=${NQ_PING_SAMPLES:-10}'),
            ("declare pingww_test_count=12", 'declare pingww_test_count=${NQ_WW_SAMPLES:-12}'),
        ]:
            if text.count(old) != 1:
                raise ValueError("NetQuality sample configuration changed; review required")
            text = text.replace(old, new)
        if text.count("-q 8") != 2:
            raise ValueError("NetQuality route configuration changed; review required")
        text = text.replace("-q 8", '-q "${NQ_TRACE_QUERIES:-8}"')
        for variable in ["response", "output"]:
            old = f'${variable} == *"traceroute to"*'
            if text.count(old) != 1:
                raise ValueError("NetQuality trace header changed; review required")
            text = text.replace(old, f'( ${variable} == *"traceroute to"* || '
                                f'${variable} == *" -> "* )')
        for old, new in [
            ("local max_retries=10", 'local max_retries=${NQ_TRACE_RETRIES:-10}'),
            ("local retry_delay=5", 'local retry_delay=${NQ_TRACE_RETRY_DELAY:-5}'),
        ]:
            if text.count(old) != 3:
                raise ValueError("NetQuality trace retries changed; review required")
            text = text.replace(old, new)
        function = "check_Net"
    else:
        raise ValueError("Unknown script kind")
    tail = f'[[ $IPV6work -ne 0 && $IPV6check -ne 0 ]]&&{function} "$IPV6" 6'
    if text.count(tail) != 1:
        raise ValueError("IPv6 exit-status guard changed; review required")
    return text.replace(tail, f'if [[ $IPV6work -ne 0 && $IPV6check -ne 0 ]];then\n'
                        f'{function} "$IPV6" 6\nfi')


def verify_and_patch(src, dst, kind):
    data = Path(src).read_bytes()
    if hashlib.sha256(data).hexdigest() != PINS[kind][3]:
        raise ValueError("Upstream checksum mismatch; refusing execution")
    Path(dst).write_text(patch_script(data.decode(), kind))


def safe_cleanup(work, mountinfo=Path("/proc/self/mountinfo"), base=Path("/var/tmp")):
    path = Path(work)
    if (path.parent != base or not path.name.startswith("nodequality-lite.")
            or path.is_symlink() or path.resolve() != path.absolute()
            or not (path / ".nodequality-lite-owned").is_file()):
        raise ValueError("Refusing to remove an unowned or unexpected work directory")
    for line in mountinfo.read_text().splitlines():
        target = line.split()[4]
        target = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), target)
        if target == str(path) or target.startswith(str(path) + "/"):
            raise ValueError("Refusing cleanup: a mount exists in the work directory")
    shutil.rmtree(path)


def validate_result(path, kind):
    result = json.loads(Path(path).read_text())
    required = ["Head", "Info", "Media"] if kind == "ip" else ["Head", "BGP", "Transfer"]
    if not isinstance(result, dict) or any(key not in result for key in required):
        raise ValueError("Upstream did not produce a complete report object")
    if not result["Head"].get("IP") or result["Head"]["IP"] == "null":
        raise ValueError("Report has no detected IP address")
    return result


def report(directory):
    root = Path(directory)
    stages = []
    for line in (root / "stages.tsv").read_text().splitlines():
        name, status, code = line.split("\t")
        stages.append({"name": name, "status": status, "exit_code": int(code)})
    expected = []
    if os.environ.get("IP_TEST", "yes") == "yes":
        expected.append("ip_quality")
    if os.environ.get("NET_MODE", "low") != "none":
        expected.append("net_quality")
    if os.environ.get("TRACE_TEST", "yes") == "yes":
        expected.append("backroute_trace")
    completed = {s["name"] for s in stages if s["status"] == "completed"}
    success = (bool(expected) and completed == set(expected) and len(stages) == len(expected)
               and all(s["exit_code"] == 0 for s in stages))
    summary = {"profile": "NodeQuality lite", "hardware": "disabled", "ipv4_only": True,
               "upload": False, "status": "completed" if success else "failed",
               "expected_stages": expected, "stages": stages}
    summary["probe_settings"] = {
        "parallelism": int(os.environ.get("NQ_MAX_THREADS", "2")),
        "china_latency_samples": int(os.environ.get("NQ_PING_SAMPLES", "10")),
        "world_latency_samples": int(os.environ.get("NQ_WW_SAMPLES", "12")),
        "trace_queries_per_hop": int(os.environ.get("NQ_TRACE_QUERIES", "8")),
        "trace_retries": int(os.environ.get("NQ_TRACE_RETRIES", "10")),
    }
    cg = Path("/sys/fs/cgroup")
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if line.startswith("0::"):
            directory = cg / line[3:].lstrip("/")
            for key in ["memory.peak", "memory.events", "cpu.stat"]:
                file = directory / key
                if file.exists():
                    summary[key] = file.read_text().strip()
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    sections = []
    for stage in stages:
        name = stage["name"]
        content = (root / f"{name}.log").read_bytes().decode(errors="replace")
        content = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", content)
        # A carriage return overwrites the current terminal line; avoid thousands
        # of saved spinner frames in the readable report. Raw logs stay intact.
        content = "\n".join(line.rsplit("\r", 1)[-1] for line in content.split("\n"))
        sections.append(f'<section><h2>{html.escape(name)}: {stage["status"]}</h2>'
                        f'<p><a href="{name}.json">JSON</a> · '
                        f'<a href="{name}.log">Original output</a></p>'
                        f'<pre>{html.escape(content)}</pre></section>')
    page = '''<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>NodeQuality lite</title>
<style>body{font:15px/1.6 system-ui;max-width:1200px;margin:auto;padding:24px;background:#f5f7fb;color:#182437}
section{background:white;padding:20px;margin:20px 0;border:1px solid #dce2ec;border-radius:12px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.5 ui-monospace,monospace}a{color:#165ac2}</style>
<h1>NodeQuality lite</h1><p>IPv4 · HardwareQuality disabled · local reports · no BenchOS or swap</p>
<p>Endpoint failures and blocked probes are retained in the original reports; a completed stage is not a claim that every endpoint passed.</p>
''' + f'<p>Run status: <strong>{summary["status"]}</strong></p><p>Probe settings: '
    page += html.escape(json.dumps(summary["probe_settings"])) + "</p>" + "".join(sections) + "</html>"
    (root / "report.html").write_text(page)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("patch")
    p.add_argument("kind", choices=PINS)
    p.add_argument("source")
    p.add_argument("destination")
    p = commands.add_parser("cleanup")
    p.add_argument("directory")
    p = commands.add_parser("validate")
    p.add_argument("kind", choices=PINS)
    p.add_argument("file")
    p = commands.add_parser("report")
    p.add_argument("directory")
    commands.add_parser("check")
    args = parser.parse_args()
    if args.command == "patch":
        verify_and_patch(args.source, args.destination, args.kind)
    elif args.command == "cleanup":
        safe_cleanup(args.directory)
    elif args.command == "validate":
        validate_result(args.file, args.kind)
    elif args.command == "report":
        report(args.directory)
    elif args.command == "check":
        memory = dict(re.findall(r"^(\w+):\s+(\d+)", Path("/proc/meminfo").read_text(), re.MULTILINE))
        disk = shutil.disk_usage("/var/tmp").free
        check_resources(disk, int(memory["MemAvailable"]))
        print(json.dumps({"free_disk_mib": disk // 1024 ** 2,
                          "available_ram_mib": int(memory["MemAvailable"]) // 1024,
                          "memory_cap_mib": 224, "disk_reserve_mib": 256,
                          "work_budget_mib": 192, "probe_parallelism": 2}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        print(f"NodeQuality lite: {exc}", file=sys.stderr)
        sys.exit(1)
