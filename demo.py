"""Exercise two servers against fake MongoDB clients and a temporary queue."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import yaml
import multi_server_automation as workflow

rules = yaml.safe_load(Path("rules.example.yaml").read_text())["rules"]
pending = set()
with TemporaryDirectory() as directory, patch.object(
    workflow, "PENDING_FILE", Path(directory) / "queue.json"
):
    for name, changes in [("east", 12), ("west", 7)]:
        client = MagicMock()
        collection = client["demo"]["input"]
        collection.update_many.return_value.modified_count = changes
        counts = Counter()
        with patch.object(workflow, "MongoClient", return_value=client):
            workflow.update_server(
                dict(name=name, uri="mock", database="demo", collection="input"),
                rules, pending, counts
            )
        collection.update_many.assert_called_once_with(
            {"username": "sample", "websitecode": 101, "status": 0}, {"$set": {"status": 209}}
        )
        print(workflow.server_summary(name, counts))
    assert workflow.load_pending_jobs() == {"sample-build"}
    print("Pending Jenkins jobs:", ", ".join(sorted(pending)))
