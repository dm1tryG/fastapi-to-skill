import ast
import subprocess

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


# --- Bool query param flags ---


def _bool_flag_spec() -> dict:
    return {
        "openapi": "3.0.3",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/tasks": {
                "get": {
                    "operationId": "list_tasks",
                    "summary": "List tasks",
                    "parameters": [
                        {"name": "done", "in": "query", "required": False, "schema": {"type": "boolean"}},
                    ],
                },
            }
        },
    }


def test_bool_query_param_gets_no_flag_counterpart(tmp_path):
    api = parse_spec(_bool_flag_spec())
    cli_path = generate_cli(api, tmp_path)
    code = cli_path.read_text()
    ast.parse(code)
    assert '"--done/--no-done"' in code


def test_cli_accepts_explicit_false_bool_flag(tmp_path):
    api = parse_spec(_bool_flag_spec())
    cli_path = generate_cli(api, tmp_path)
    result = subprocess.run(
        ["python", str(cli_path), "list-tasks", "--no-done", "--help"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "No such option" not in result.stdout + result.stderr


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
    # update_user should have both --notify (bool flag pair) and --body
    assert '"--notify/--no-notify"' in code
    assert '"--body"' in code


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
