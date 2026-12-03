"""Export the v2 API contract from the same models used for HTTP validation."""
import json
from pathlib import Path
import tempfile

from .api import create_app


def main():
    with tempfile.TemporaryDirectory() as directory:
        app = create_app(evidence=object(), database=Path(directory) / "contract.sqlite3")
        schema = app.openapi()
    schema["paths"] = {path: entry for path, entry in schema["paths"].items() if path.startswith("/v2/")}
    print(json.dumps(schema, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
