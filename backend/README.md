# ProspectAI backend

The FastAPI backend of ProspectAI. See the [project README](../README.md) and
[docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).

```bash
pip install -e ".[dev]"
prospectai paths     # show where private data is stored
prospectai serve     # start on http://127.0.0.1:8765
pytest
ruff check .
```
