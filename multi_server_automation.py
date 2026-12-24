
#!/usr/bin/env python3

from collections import Counter
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
from pathlib import Path
from urllib.parse import quote

import requests
import yaml
from dotenv import load_dotenv
from pymongo import MongoClient


BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

RULES_FILE = BASE_DIR / "rules.yaml"

PENDING_FILE = BASE_DIR / "pending_jenkins_jobs.json"

LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

LOG_FILE = LOG_DIR / "multi_server_automation.log"
CRON_LOG = LOG_DIR / "workflow_cron.log"

TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "30"))

JENKINS_URL = os.getenv("JENKINS_URL", "").rstrip("/")
JENKINS_USERNAME = os.getenv("JENKINS_USERNAME")
JENKINS_API_TOKEN = os.getenv("JENKINS_API_TOKEN")
JENKINS_FOLDER = os.getenv("JENKINS_FOLDER")


def log_file(path, size):
    return RotatingFileHandler(path, maxBytes=size, backupCount=3, encoding="utf-8")


def summary_handler():
    # Cron redirects stdout to this file. Use a rotating writer for that
    # destination, but keep stdout for interactive and piped invocations.
    try:
        if os.path.samefile(sys.stdout.fileno(), CRON_LOG):
            return log_file(CRON_LOG, 128 * 1024)
    except (OSError, ValueError, AttributeError):
        pass
    return logging.StreamHandler(sys.stdout)


logger = logging.getLogger("multi_server_automation")
logger.setLevel(logging.INFO)
logger.propagate = False
details = log_file(LOG_FILE, 1024 * 1024)
details.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(details)

summary = logging.getLogger("workflow_summary")
summary.setLevel(logging.INFO)
summary.propagate = False
output = summary_handler()
output.setFormatter(logging.Formatter("%(asctime)s | %(message)s", "%Y-%m-%d %H:%M:%S"))
summary.addHandler(output)


# ---------------------------------------------------------
# SERVERS
# ---------------------------------------------------------

def get_servers():

    servers = [
        {
            "name": "SERVER1",
            "uri": os.getenv("MONGO_URI"),
            "database": os.getenv(
                "MONGO_DATABASE",
                "HotelRates_Live"
            ),
            "collection": os.getenv(
                "MONGO_COLLECTION",
                "Input"
            ),
        },
        {
            "name": "SERVER2",
            "uri": os.getenv("SERVER2_MONGO_URI"),
            "database": os.getenv(
                "SERVER2_MONGO_DATABASE",
                "HotelRates_Live"
            ),
            "collection": os.getenv(
                "SERVER2_MONGO_COLLECTION",
                "Input"
            ),
        },
    ]

    for server in servers:
        if not server["uri"]:
            raise ValueError(
                f"MongoDB URI missing for {server['name']}"
            )

    return servers


# ---------------------------------------------------------
# LOAD RULES
# ---------------------------------------------------------

def load_rules():

    with open(RULES_FILE, "r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    if not config or not isinstance(config.get("rules"), list):
        raise ValueError("Invalid rules.yaml")

    return config["rules"]


# ---------------------------------------------------------
# PERSISTENT JENKINS RETRY QUEUE
# ---------------------------------------------------------

def load_pending_jobs():

    if not PENDING_FILE.exists():
        return set()

    with open(PENDING_FILE, "r", encoding="utf-8") as file:
        data = json.load(file)

    return set(data.get("jobs", []))


def save_pending_jobs(jobs):

    temp_file = PENDING_FILE.with_suffix(".tmp")

    with open(temp_file, "w", encoding="utf-8") as file:

        json.dump(
            {"jobs": sorted(jobs)},
            file,
            indent=2,
        )

    temp_file.replace(PENDING_FILE)


# ---------------------------------------------------------
# UPDATE ONE SERVER
# ---------------------------------------------------------

def server_summary(name, counts, failed=False):
    result = f"{name}=ERROR" if failed else f"{name}={sum(counts.values())}"
    if counts:
        pairs = ", ".join(f"{code}={counts[code]}" for code in sorted(counts))
        result += f" [websitecode {pairs}]"
    return result


def update_server(server, rules, pending_jobs, counts):

    logger.info(
        "Processing %s | Database=%s | Collection=%s",
        server["name"],
        server["database"],
        server["collection"],
    )

    client = MongoClient(
        server["uri"],
        serverSelectionTimeoutMS=TIMEOUT * 1000,
        connectTimeoutMS=TIMEOUT * 1000,
    )

    try:

        client.admin.command("ping")

        collection = client[
            server["database"]
        ][
            server["collection"]
        ]

        server_modified = 0

        for rule in rules:

            username = rule["username"]
            websitecode = int(rule["websitecode"])
            old_status = int(rule["old_status"])
            new_status = int(rule["new_status"])

            query = {
                "username": username,
                "websitecode": websitecode,
                "status": old_status,
            }

            update = {
                "$set": {
                    "status": new_status
                }
            }

            result = collection.update_many(
                query,
                update,
            )

            modified = result.modified_count

            server_modified += modified

            if modified > 0:
                counts[websitecode] += modified

                logger.info(
                    "%s | websitecode=%s | modified=%s",
                    server["name"],
                    websitecode,
                    modified,
                )

                # Save a pending Jenkins trigger immediately.
                pending_jobs.add(rule["jenkins_job"])

                save_pending_jobs(pending_jobs)

        logger.info(
            "%s | total modified=%s",
            server["name"],
            server_modified,
        )

        return server_modified

    finally:
        client.close()


# ---------------------------------------------------------
# JENKINS
# ---------------------------------------------------------

def trigger_jenkins(job_name):

    folder = quote(JENKINS_FOLDER, safe="")
    job = quote(job_name, safe="")

    url = (
        f"{JENKINS_URL}"
        f"/job/{folder}"
        f"/job/{job}"
        f"/build"
    )

    response = requests.post(
        url,
        auth=(
            JENKINS_USERNAME,
            JENKINS_API_TOKEN,
        ),
        timeout=TIMEOUT,
    )

    if response.status_code not in (200, 201, 202):

        raise RuntimeError(
            f"Jenkins failed for {job_name}: "
            f"HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )

    logger.info(
        "Jenkins triggered: %s",
        job_name,
    )

    queue_url = response.headers.get("Location")

    if queue_url:
        logger.info("Jenkins queue: %s", queue_url)


# ---------------------------------------------------------
# MAIN
# ---------------------------------------------------------

def main():

    logger.info("Multi-server automation started")
    results = []
    triggered = 0
    failures = []

    try:

        rules = load_rules()
        servers = get_servers()

        if not JENKINS_URL or not JENKINS_FOLDER or not JENKINS_USERNAME or not JENKINS_API_TOKEN:
            raise ValueError("Jenkins credentials missing")

        # Load jobs left pending by any previous failed trigger.
        pending_jobs = load_pending_jobs()

        total_modified = 0

        # Update both MongoDB servers.
        for server in servers:
            counts = Counter()

            try:

                modified = update_server(
                    server,
                    rules,
                    pending_jobs,
                    counts,
                )

                total_modified += modified
                results.append(server_summary(server["name"], counts))

            except Exception as exc:

                message = f"{server['name']}: {exc}"

                results.append(server_summary(server["name"], counts, failed=True))
                failures.append(f"{server['name']} {type(exc).__name__}")

                logger.error(
                    "Server processing failed: %s",
                    message,
                )

        # Trigger each unique Jenkins job once.
        # Failed triggers remain in pending_jenkins_jobs.json
        # and will be retried on the next scheduled run.

        for job_name in sorted(pending_jobs):

            try:

                trigger_jenkins(job_name)
                triggered += 1

                pending_jobs.remove(job_name)

                save_pending_jobs(pending_jobs)

            except Exception as exc:

                message = f"{job_name}: {exc}"

                failures.append(f"Jenkins {type(exc).__name__}")

                logger.error(
                    "Jenkins trigger failed: %s",
                    message,
                )

        logger.info(
            "Total MongoDB records modified: %s",
            total_modified,
        )

        if not total_modified and not triggered and not failures:
            logger.info("No changes found. Jenkins not triggered.")

        if failures:
            logger.error(
                "Automation completed with errors."
            )
            return 1

        logger.info(
            "Multi-server automation completed successfully."
        )

        return 0

    except Exception as exc:

        failures.append(type(exc).__name__)
        logger.exception(
            "Multi-server automation failed: %s",
            exc,
        )

        return 1

    finally:
        status = "ERROR" if failures else "OK"
        fields = [status, *results, f"Jenkins triggered={triggered}"]
        if failures:
            fields.extend([failures[0], f"See {LOG_FILE.name}"])
        summary.log(logging.ERROR if failures else logging.INFO, " | ".join(fields))


if __name__ == "__main__":
    sys.exit(main())
