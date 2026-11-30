import os

from src.config import load_environment


def test_load_environment_preserves_existing_values(tmp_path, monkeypatch):
    dotenv_path = tmp_path / ".env"
    dotenv_path.write_text("TEST_EXISTING=from-file\nTEST_DEFAULT=from-file\n")
    monkeypatch.setenv("TEST_EXISTING", "from-shell")
    monkeypatch.setenv("TEST_DEFAULT", "")
    monkeypatch.delenv("TEST_DEFAULT")

    load_environment(dotenv_path)

    assert os.environ["TEST_EXISTING"] == "from-shell"
    assert os.environ["TEST_DEFAULT"] == "from-file"
