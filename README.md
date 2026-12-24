# MongoDB → Jenkins Dispatcher

Apply status rules across two MongoDB servers and queue Jenkins builds only when records change.

![19 changes, one build request — synthetic demo output](docs/snapshot.svg)

**19 changes, one build request** · [Plain text](docs/output.txt)

Both servers match the same rule. The dispatcher saves the job name in a set, so the two updates produce one pending build. The demo uses a temporary queue and mocked databases.

```mermaid
flowchart LR
    A["YAML rules"] --> B["Status update"] --> C["Job queue"] --> D["Jenkins"]
```

## Try it offline

Use Python 3.11 or newer. From the repository root on Linux or macOS, run

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python demo.py
```

For connected runs, copy [`.env.example`](.env.example) to `.env` and supply your own settings. Keep credentials and run data out of Git.

## Run against a test environment

1. Fill in both MongoDB connections, database names and collections in `.env`. Set the Jenkins URL, folder, username and API token.
2. Copy [rules.example.yaml](rules.example.yaml) to `rules.yaml`. Each rule matches a username, website code and current status. The sample changes status from 0 to 209.
3. Check the matching document counts first. **Running `python multi_server_automation.py` writes to MongoDB and can start builds.**

Keep `pending_jenkins_jobs.json` between runs. A failed trigger stays queued. If a request times out, check the Jenkins build history before retrying because the server may have accepted it. Avoid overlapping runs.
