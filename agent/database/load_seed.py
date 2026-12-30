"""Load into an empty schema with psql. Connection settings come from libpq."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
TABLES = ("locations providers care_teams provider_locations insurance_plans queues patients "
          "slots appointments surgeries imaging_records cases care_problems prescriptions "
          "knowledge_documents knowledge_chunks").split()


def sql():
    data = json.loads((ROOT / "data/seed.json").read_text())
    data["knowledge_documents"] = json.loads((ROOT / "knowledge_base.json").read_text())
    data["knowledge_chunks"] = json.loads((ROOT / "data/knowledge_chunks.json").read_text())
    for patient in data["patients"]:
        patient.pop("age_years")
    for chunk in data["knowledge_chunks"]:
        chunk["embedding"] = json.dumps(chunk["embedding"])
    zone = json.loads((ROOT / "clinic_rules.json").read_text())["timezone"]
    yield "BEGIN; SET LOCAL standard_conforming_strings=on;"
    yield "SET LOCAL TIME ZONE '" + zone.replace("'", "''") + "';"
    for table in TABLES:
        rows = data[table]
        columns = list(rows[0])
        if any(set(row) != set(columns) for row in rows):
            raise ValueError(f"Inconsistent columns in {table}")
        fields = ",".join('"' + c.replace('"','""') + '"' for c in columns)
        payload = json.dumps(rows).replace("'", "''")
        yield f"INSERT INTO {table} ({fields}) SELECT {fields} FROM jsonb_populate_recordset(NULL::{table}, '{payload}');"
    yield "COMMIT;"


if __name__ == "__main__":
    subprocess.run(["psql", "-X", "-v", "ON_ERROR_STOP=1"], input="\n".join(sql()), text=True, check=True)
