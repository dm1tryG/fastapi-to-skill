import ast
import http.server
import json
import os
import subprocess
import threading

from fastapi_to_skill.generators import generate_cli, generate_install_script, generate_skill
from fastapi_to_skill.parser import parse_spec


def test_generate_cli_valid_python(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    cli_path = generate_cli(api, tmp_path)
    assert cli_path.exists()
    code = cli_path.read_text()
    ast.parse(code)
    assert "list-pets" in code
    assert "create-pet" in code
    assert "get-pet" in code
    assert "delete-pet" in code


def test_generate_cli_has_search(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    assert "search" in code
    assert "search_commands" in code


# --- Skill generation (Agent Skills format) ---


def test_generate_skill(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    skill_path = generate_skill(api, tmp_path)
    assert skill_path.exists()
    content = skill_path.read_text()
    assert "Petstore" in content
    assert "list-pets" in content
    assert content.startswith("---")
    assert "name:" in content
    assert "description:" in content
    assert "allowed-tools:" in content
    assert "${CLAUDE_SKILL_DIR}" in content


def test_generate_skill_has_setup(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    skill_path = generate_skill(api, tmp_path)
    content = skill_path.read_text()
    assert "Setup" in content
    assert "pip install" in content
    assert "PETSTORE_TOKEN" in content


def test_generate_skill_auth(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    skill_path = generate_skill(api, tmp_path)
    content = skill_path.read_text()
    assert "Authentication" in content
    assert "PETSTORE_TOKEN" in content


# --- install.sh ---


def test_generate_install_script(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    path = generate_install_script(api, tmp_path)
    assert path.exists()
    assert path.stat().st_mode & 0o111  # executable
    content = path.read_text()
    # default URL is <base_url>/skill
    assert "https://petstore.example.com/v1/skill" in content
    assert "PETSTORE_SKILL_URL" in content
    # installs into the agent's skills directory
    assert ".claude/skills/petstore" in content
    assert "cli.py" in content
    assert "SKILL.md" in content


def test_generate_install_script_custom_url(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    path = generate_install_script(api, tmp_path, skill_url="https://cdn.example.com/petstore/")
    content = path.read_text()
    assert "https://cdn.example.com/petstore/install.sh" in content
    assert 'PETSTORE_SKILL_URL:-https://cdn.example.com/petstore}' in content


def test_install_script_valid_sh(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    path = generate_install_script(api, tmp_path)
    result = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


# --- Full pipeline ---


def test_full_pipeline(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    cli_path = generate_cli(api, tmp_path)
    skill_path = generate_skill(api, tmp_path)
    assert cli_path.exists()
    assert skill_path.exists()
    ast.parse(cli_path.read_text())


# --- Complex spec tests ---


def test_complex_cli_valid_python(complex_spec, tmp_path):
    api = parse_spec(complex_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    ast.parse(code)


def test_complex_cli_command_names(complex_spec, tmp_path):
    api = parse_spec(complex_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    # Clean names, no path segments leaking
    assert '"list-users"' in code
    assert '"create-user"' in code
    assert '"create-order"' in code
    assert '"get-order"' in code
    assert '"get-stats"' in code
    # Should NOT have ugly suffixes
    assert '"create-order-users"' not in code
    assert '"get-stats-admin"' not in code


def test_complex_cli_body_schema_enum(complex_spec, tmp_path):
    api = parse_spec(complex_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    # Enum values should appear in docstring
    assert "enum(" in code
    assert "'admin'" in code
    assert "'customer'" in code
    assert "'seller'" in code


def test_complex_cli_body_schema_nested(complex_spec, tmp_path):
    api = parse_spec(complex_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    # Nested Address fields should appear
    assert "street:" in code
    assert "city:" in code
    assert "Address" in code


def test_complex_cli_query_and_body(complex_spec, tmp_path):
    api = parse_spec(complex_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    # update_user should have both --notify and --body
    assert '"--notify"' in code
    assert '"--body"' in code


# --- Typed per-field body options (flat schemas) ---


def test_flat_body_schema_generates_typed_options(petstore_spec, tmp_path):
    """create-pet's body ({name: str, tag: str}) is flat, so it should get
    per-field --name/--tag options instead of a raw --body JSON string."""
    api = parse_spec(petstore_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    ast.parse(code)
    assert 'typer.Option(..., "--name"' in code
    assert 'typer.Option(None, "--tag"' in code
    assert '"--body"' not in code


def test_nested_body_schema_falls_back_to_raw_body(complex_spec, tmp_path):
    """create-user's body has a nested "address" object, so it's too complex
    to flatten and should keep the raw --body JSON escape hatch."""
    api = parse_spec(complex_spec)
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    assert '"--body"' in code
    assert '"--name"' not in code


def test_cli_assembles_typed_body_fields_into_json(petstore_spec, tmp_path):
    """The generated CLI should send {"name": ..., "tag": ...} built from the
    typed options, not require the caller to hand-assemble JSON."""
    api = parse_spec(petstore_spec)
    cli_path = generate_cli(api, tmp_path)

    received = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            received["body"] = json.loads(self.rfile.read(length))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        env = {**os.environ, "PETSTORE_BASE_URL": f"http://127.0.0.1:{port}"}
        result = subprocess.run(
            ["python", str(cli_path), "create-pet", "--name", "Rex", "--tag", "dog"],
            capture_output=True,
            text=True,
            env=env,
        )
    finally:
        server.shutdown()
    assert result.returncode == 0, result.stderr
    assert received["body"] == {"name": "Rex", "tag": "dog"}


def test_cli_missing_required_body_field_errors_cleanly(petstore_spec, tmp_path):
    api = parse_spec(petstore_spec)
    cli_path = generate_cli(api, tmp_path)
    result = subprocess.run(
        ["python", str(cli_path), "create-pet", "--tag", "dog"],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "Missing option" in result.stdout or "Missing option" in result.stderr


def test_complex_skill_multiple_tags(complex_spec, tmp_path):
    api = parse_spec(complex_spec)
    skill_path = generate_skill(api, tmp_path)
    content = skill_path.read_text()
    assert "### users" in content
    assert "### orders" in content
    assert "### admin" in content


def test_complex_full_pipeline(complex_spec, tmp_path):
    api = parse_spec(complex_spec)
    cli_path = generate_cli(api, tmp_path)
    skill_path = generate_skill(api, tmp_path)
    assert cli_path.exists()
    assert skill_path.exists()
    ast.parse(cli_path.read_text())
