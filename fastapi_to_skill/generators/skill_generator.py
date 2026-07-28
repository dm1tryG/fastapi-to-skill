from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from ..models import APISpec
from .cli_generator import _body_schema_help

TEMPLATES_DIR = Path(__file__).parent.parent / "templates"
TEMPLATE_NAME = "skill.md.jinja2"


def _slugify(text: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text)
    return text.strip("-").lower()


def _env_prefix(title: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", title.upper()).strip("_")


def _oneline(text: str) -> str:
    return " ".join(text.replace("\n", " ").split())


def _truncate(text: str, length: int = 1024) -> str:
    if len(text) <= length:
        return text
    return text[: length - 3] + "..."


def _group_by_tag(spec: APISpec) -> dict[str, list]:
    groups: dict[str, list] = defaultdict(list)
    for ep in spec.endpoints:
        tag = ep.tags[0] if ep.tags else "General"
        groups[tag].append(ep)
    return dict(groups)


def _body_schema_help_md(schema: dict) -> str:
    """Render body schema help with real newlines, for embedding in Markdown
    (the cli_generator version uses "\\n" so it survives as a Python docstring)."""
    return _body_schema_help(schema).replace("\\n", "\n")


def _example_value(field: dict):
    """Produce a realistic example value for a resolved JSON Schema field."""
    if "example" in field:
        return field["example"]
    if "default" in field:
        return field["default"]
    if "enum" in field:
        return field["enum"][0]
    ftype = field.get("type", "string")
    if ftype == "object" and "properties" in field:
        return _example_payload(field)
    if ftype == "array":
        return [_example_value(field.get("items", {}))]
    return {
        "string": "string",
        "integer": 0,
        "number": 0.0,
        "boolean": True,
    }.get(ftype, "value")


def _example_payload(schema: dict) -> dict:
    """Build a realistic example request-body payload from a resolved schema."""
    return {name: _example_value(field) for name, field in schema.get("properties", {}).items()}


def _example_payload_json(schema: dict) -> str:
    if not schema.get("properties"):
        return '{"key": "value"}'
    return json.dumps(_example_payload(schema))


def _get_env_vars(spec: APISpec, env_prefix: str) -> list[str]:
    """Collect all environment variables the generated CLI uses."""
    env_vars = [f"{env_prefix}_BASE_URL"]
    for auth in spec.auth_schemes:
        if auth.type == "apiKey":
            env_vars.append(f"{env_prefix}_API_KEY")
        elif auth.type in ("http", "oauth2"):
            env_vars.append(f"{env_prefix}_TOKEN")
    return env_vars


def generate_skill(spec: APISpec, output_dir: Path) -> Path:
    """Generate a SKILL.md file from an APISpec in the Agent Skills format."""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["slugify"] = _slugify
    env.filters["oneline"] = _oneline
    env.filters["truncate"] = _truncate
    env.filters["body_schema_help"] = _body_schema_help_md
    env.filters["example_payload_json"] = _example_payload_json

    template = env.get_template(TEMPLATE_NAME)

    prefix = _env_prefix(spec.title)
    result = template.render(
        spec=spec,
        env_prefix=prefix,
        env_vars=_get_env_vars(spec, prefix),
        endpoints_by_tag=_group_by_tag(spec),
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "SKILL.md"
    output_path.write_text(result, encoding="utf-8")
    return output_path
