# MongoDB → Jenkins Dispatcher

**19 documents change. One build enters the queue.** Two MongoDB servers can match the same rule. The dispatcher groups pending requests by Jenkins job name before triggering a build.

![Demo showing 12 east and 7 west updates feeding one job](docs/dispatch.svg)

### Follow a rule

| Match | Write | Dispatch |
| --- | --- | --- |
| User `sample`, website `101`, status `0` | Set status to `209` | Queue `sample-build` when at least one document changes |

[Rule definition](rules.example.yaml) · [Dispatcher source](multi_server_automation.py) · [Mocked databases](demo.py)

The offline run checks the update filter and reads the pending job back from a temporary queue.

<details>
<summary>View the offline terminal run</summary>

![19 changes, one build request — synthetic demo output](docs/snapshot.svg)

[Read the demo output](docs/output.txt)

</details>

## Reproduce the dispatch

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
