import datetime
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import sqlalchemy as sa
from dbos import DBOS, DBOSClient
from dbos._schemas.system_database import SystemSchema


class ServiceOutage(Exception):
    pass


@DBOS.step()
def first_step():
    return "checkpoint"


@DBOS.step()
def failing_step():
    raise ServiceOutage("service unavailable")


@DBOS.workflow()
def workflow():
    first_step()
    failing_step()


readme = Path("README.md").read_text()
for code in re.findall(r"```python\n(.*?)```", readme, re.S):
    compile(code, "README snippet", "exec")
code = readme.split("Programmatic Workflow Management", 1)[1].split("```python", 1)[1].split("```", 1)[0]
with TemporaryDirectory() as tmp:
    url = f"sqlite:///{tmp}/workflow.sqlite"
    dbos = DBOS(config={"name": "readme-smoke", "system_database_url": url, "enable_otlp": False})
    DBOS.launch()
    try:
        workflow()
    except ServiceOutage:
        pass
    else:
        raise AssertionError("test workflow did not fail")
    failed = DBOS.list_workflows(status="ERROR")
    assert len(failed) == 1
    failed_id = failed[0].workflow_id
    stamp = int(datetime.datetime(2025, 4, 22, 4, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    with dbos._sys_db.engine.begin() as connection:
        connection.execute(sa.update(SystemSchema.workflow_status).where(SystemSchema.workflow_status.c.workflow_uuid == failed_id).values(created_at=stamp))
    DBOS.destroy(destroy_registry=True)
    exec(code, {"system_database_url": url, "ServiceOutage": ServiceOutage})
    client = DBOSClient(system_database_url=url)
    try:
        forks = client.list_workflows(forked_from=[failed_id])
        assert len(forks) == 1, forks
        steps = client.list_workflow_steps(forks[0].workflow_id)
        assert [step["function_id"] for step in steps] == [1], steps
        assert steps[0]["output"] == "checkpoint"
        assert steps[0]["error"] is None
    finally:
        client.destroy()
print("README recovery snippet forked the failed workflow from step 2 with no DBOS app running")
