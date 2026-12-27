import ast
from pathlib import Path
import shutil
import subprocess

import pytest

APPS = Path(__file__).resolve().parents[1] / "apps"


def read(path):
    return (APPS / path).read_text(encoding="utf-8")


def test_backend_defines_every_endpoint():
    functions = {node.name for node in ast.parse(read("backend/app.py")).body if isinstance(node, ast.FunctionDef)}
    assert functions >= {"health", "db_health", "version", "create_record", "list_records", "update_record", "delete_record", "low_stock_report"}


def test_health_does_not_name_a_fixed_primary():
    assert "db_primary" not in read("backend/app.py")


def test_migrations_never_destroy_data():
    model = read("backend/models.py")
    for path in (APPS / "backend/migrations/versions").glob("*.py"):
        migration = path.read_text(encoding="utf-8")
        assert 'raise RuntimeError("Destructive schema downgrade disabled' in migration
        assert "op.drop_" not in migration and "DROP" not in migration.upper().replace("NEVER DROP", "")
    for table in ("categories", "products", "customers", "orders"):
        assert f'__tablename__ = "{table}"' in model


def test_frontend_uses_the_api():
    html = read("frontend/index.html")
    for phrase in ("MeowCloud Elastic Infrastructure", "/api/", "meow_demo_token", "categories", "products", "customers", "orders",
                   "stockThreshold", "reports/low-stock"):
        assert phrase in html


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_frontend_script_is_valid_javascript(tmp_path):
    script = tmp_path / "page.js"
    script.write_text(read("frontend/index.html").split("<script>", 1)[1].split("</script>", 1)[0], encoding="utf-8")
    subprocess.run(["node", "--check", str(script)], check=True)
