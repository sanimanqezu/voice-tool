"""Guards the self-contained Colab notebook.

The notebook carries backend_client.py inside itself (so there's no second file
to upload) and reads its secrets from Colab Secrets (so nothing is pasted each
run). These tests pin both: the embedded copy stays byte-for-byte in sync with
the real module, and the config cell sources its secrets from userdata.
"""
import ast
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
NOTEBOOK = HERE.parent / "voice_clone.ipynb"
CLIENT = HERE.parent / "backend_client.py"


def _code_cells():
    nb = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    return ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]


def _embedded_client_src():
    for text in _code_cells():
        if "_BACKEND_CLIENT_SRC" not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_BACKEND_CLIENT_SRC"
                for t in node.targets
            ):
                return ast.literal_eval(node.value)
    return None


def test_notebook_embeds_backend_client_verbatim():
    embedded = _embedded_client_src()
    assert embedded is not None, "notebook must embed _BACKEND_CLIENT_SRC"
    assert embedded == CLIENT.read_text(encoding="utf-8"), (
        "embedded backend_client is out of sync with training/backend_client.py"
    )


def test_embedded_cell_writes_the_module_to_disk():
    cell = next((t for t in _code_cells() if "_BACKEND_CLIENT_SRC" in t), "")
    assert 'open("backend_client.py"' in cell
    assert ".write(_BACKEND_CLIENT_SRC)" in cell


def test_config_cell_reads_secrets_from_userdata():
    cfg = next((t for t in _code_cells() if "BACKEND_URL" in t), "")
    assert "userdata" in cfg, "config must read Colab Secrets via google.colab.userdata"
    assert "COLAB_TOKEN" in cfg
    assert "VOICE_PASSPHRASE" in cfg


def test_every_code_cell_compiles():
    for text in _code_cells():
        # Strip Colab magics / shell lines that aren't valid pure Python.
        lines = [l for l in text.splitlines() if not l.lstrip().startswith(("%", "!"))]
        compile("\n".join(lines), "<cell>", "exec")
