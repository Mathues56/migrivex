import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter

VERSION = "0.1.0"
TIMEOUT = 15

ALLOWED_COMMANDS = {
    "client": ["--version"],
    "context": ["context", "show"],
    "endpoint": [
        "context", "inspect",
        "--format", "{{.Endpoints.docker.Host}}"
    ],
    "engine": [
        "version",
        "--format", "{{.Server.Version}}"
    ],
    "containers": [
        "ps", "-a",
        "--format", "{{json .}}"
    ],
    "volumes": [
        "volume", "ls",
        "--format", "{{json .}}"
    ]
}


def run_command(action, context=None):

    if action not in ALLOWED_COMMANDS:
        raise ValueError("Command not allowed")

    executable = shutil.which("docker")

    if not executable:
        return {
            "ok": False,
            "reason": "docker_not_found"
        }

    command = [executable]

    if context:
        command.extend(["--context", context])

    command.extend(ALLOWED_COMMANDS[action])

    try:

        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
            shell=False
        )

        return {
            "ok": result.returncode == 0,
            "output": (
                result.stdout.strip()
                if result.returncode == 0
                else ""
            ),
            "reason": (
                None if result.returncode == 0
                else "command_failed"
            )
        }

    except subprocess.TimeoutExpired:

        return {
            "ok": False,
            "reason": "timeout"
        }

    except OSError:

        return {
            "ok": False,
            "reason": "execution_failed"
        }


def parse_rows(output):

    rows = []

    for line in output.splitlines():

        if line.strip():

            item = json.loads(line)

            if not isinstance(item, dict):
                raise ValueError("Invalid Docker response")

            rows.append(item)

    return rows


def is_local_endpoint(endpoint):

    return endpoint.startswith(
        ("unix:///", "npipe:////./pipe/")
    )


def summarize_containers(rows):

    states = Counter()
    health = Counter()

    for row in rows:

        state = str(
            row.get("State", "unknown")
        ).lower()

        status = str(
            row.get("Status", "")
        ).lower()

        states[state] += 1

        if "(unhealthy)" in status:
            health["unhealthy"] += 1

        elif "(healthy)" in status:
            health["healthy"] += 1

        elif "(health: starting)" in status:
            health["starting"] += 1

        else:
            health["unknown"] += 1

    return {
        "total": len(rows),
        "states": dict(states),
        "health": dict(health)
    }


def diagnose(runner=run_command):

    report = {
        "tool": "sql-toolkit-docker-doctor",
        "version": VERSION,
        "status": "unknown",
        "docker_cli": False,
        "local_context": False,
        "docker_engine": False,
        "containers": None,
        "volumes": None,
        "findings": [],
        "project_association_verified": False,
        "postgresql_connectivity_verified": False,
        "automatic_repair": False,
        "container_modified": False,
        "volume_modified": False,
        "database_modified": False
    }

    def finding(code, message):

        report["findings"].append({
            "code": code,
            "message": message
        })

    client = runner("client")

    if not client["ok"]:

        report["status"] = "blocked"

        finding(
            "docker_cli_unavailable",
            "Docker CLI is unavailable."
        )

        return report

    report["docker_cli"] = True

    context_result = runner("context")

    if not context_result["ok"]:

        report["status"] = "blocked"

        finding(
            "context_unavailable",
            "Unable to identify Docker context."
        )

        return report

    context = context_result["output"]

    if not context or context.startswith("-"):

        report["status"] = "blocked"
        return report

    endpoint = runner("endpoint", context)

    if (
        not endpoint["ok"]
        or not is_local_endpoint(
            endpoint.get("output", "")
        )
    ):

        report["status"] = "blocked"

        finding(
            "unsupported_endpoint",
            "Only local socket endpoints are supported."
        )

        return report

    report["local_context"] = True

    engine = runner("engine", context)

    if not engine["ok"] or not engine.get("output"):

        report["status"] = "blocked"

        finding(
            "docker_engine_unavailable",
            "Check Docker Engine readiness."
        )

        return report

    report["docker_engine"] = True

    containers = runner("containers", context)
    volumes = runner("volumes", context)

    if containers["ok"]:

        try:

            report["containers"] = summarize_containers(
                parse_rows(containers["output"])
            )

        except (ValueError, TypeError):

            finding(
                "invalid_container_response",
                "Unable to interpret container metadata."
            )

    else:

        finding(
            "container_listing_failed",
            "Unable to list containers."
        )

    if volumes["ok"]:

        try:

            report["volumes"] = {
                "total": len(
                    parse_rows(volumes["output"])
                )
            }

        except (ValueError, TypeError):

            finding(
                "invalid_volume_response",
                "Unable to interpret volume metadata."
            )

    else:

        finding(
            "volume_listing_failed",
            "Unable to list volumes."
        )

    if (
        report["containers"] is None
        or report["volumes"] is None
    ):

        report["status"] = "partial"
        return report

    states = report["containers"]["states"]
    health = report["containers"]["health"]

    if health.get("unhealthy", 0):

        finding(
            "unhealthy_containers",
            "One or more containers report unhealthy status."
        )

    if states.get("restarting", 0):

        finding(
            "restarting_containers",
            "One or more containers are restarting."
        )

    if states.get("dead", 0):

        finding(
            "dead_containers",
            "One or more containers report dead status."
        )

    if not report["containers"]["total"]:

        finding(
            "no_containers",
            "No containers were found."
        )

    report["status"] = (
        "review_required"
        if report["findings"]
        else "ok"
    )

    return report


def selftest():

    def fixture(overrides=None):

        responses = {
            "client": {
                "ok": True,
                "output": "Docker fixture"
            },
            "context": {
                "ok": True,
                "output": "default"
            },
            "endpoint": {
                "ok": True,
                "output": "unix:///var/run/docker.sock"
            },
            "engine": {
                "ok": True,
                "output": "fixture-version"
            },
            "containers": {
                "ok": True,
                "output": json.dumps({
                    "State": "running",
                    "Status": "Up (healthy)"
                })
            },
            "volumes": {
                "ok": True,
                "output": json.dumps({
                    "Name": "fixture-volume"
                })
            }
        }

        responses.update(overrides or {})

        def runner(action, context=None):
            return responses[action]

        return runner

    healthy = diagnose(fixture())

    unavailable = diagnose(fixture({
        "client": {"ok": False}
    }))

    offline = diagnose(fixture({
        "engine": {"ok": False}
    }))

    remote = diagnose(fixture({
        "endpoint": {
            "ok": True,
            "output": "ssh://remote.example"
        }
    }))

    unhealthy = diagnose(fixture({
        "containers": {
            "ok": True,
            "output": json.dumps({
                "State": "running",
                "Status": "Up (unhealthy)"
            })
        }
    }))

    partial = diagnose(fixture({
        "volumes": {"ok": False}
    }))

    malformed = diagnose(fixture({
        "containers": {
            "ok": True,
            "output": "invalid-json"
        }
    }))

    tests = {
        "healthy_engine": healthy["status"] == "ok",
        "missing_cli": unavailable["status"] == "blocked",
        "offline_engine": offline["status"] == "blocked",
        "remote_context_blocked": (
            remote["status"] == "blocked"
        ),
        "unhealthy_container": (
            unhealthy["status"] == "review_required"
        ),
        "partial_response": partial["status"] == "partial",
        "malformed_response": (
            malformed["status"] == "partial"
        ),
        "volume_detection": (
            healthy["volumes"]["total"] == 1
        ),
        "no_container_modification": (
            healthy["container_modified"] is False
        ),
        "no_volume_modification": (
            healthy["volume_modified"] is False
        )
    }

    try:

        run_command("unsupported_action")
        tests["command_allowlist"] = False

    except ValueError:

        tests["command_allowlist"] = True

    return {
        "status": (
            "ok" if all(tests.values()) else "failed"
        ),
        "tests": tests,
        "test_environment": "simulated_docker",
        "database_modified": False
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["selftest", "doctor"]
    )

    args = parser.parse_args()

    report = (
        selftest()
        if args.command == "selftest"
        else diagnose()
    )

    print(json.dumps(
        report,
        ensure_ascii=True,
        indent=2
    ))

    return {
        "ok": 0,
        "review_required": 2,
        "partial": 2,
        "blocked": 3,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
