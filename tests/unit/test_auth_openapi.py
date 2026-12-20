from pathlib import Path

import yaml

SPEC_PATH = Path(__file__).resolve().parents[2] / "contracts" / "auth.openapi.yaml"


def test_openapi_schema_references_resolve():
    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))

    def check_references(value):
        if isinstance(value, dict):
            if "$ref" in value:
                reference = value["$ref"]
                assert reference.startswith("#/")

                target = spec
                for part in reference[2:].split("/"):
                    key = part.replace("~1", "/").replace("~0", "~")
                    target = target[key]

            for child in value.values():
                check_references(child)

        elif isinstance(value, list):
            for child in value:
                check_references(child)

    check_references(spec)


def test_contract_tracks_backend():
    from services.backend.app.main import app

    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    live = app.openapi()
    assert spec["openapi"] == live["openapi"]
    assert spec["paths"].keys() == live["paths"].keys()
    assert (
        spec["components"]["securitySchemes"] == live["components"]["securitySchemes"]
    )
    for path, methods in live["paths"].items():
        assert spec["paths"][path].keys() == methods.keys()
        for method, operation in methods.items():
            documented = spec["paths"][path][method]
            assert documented.get("parameters") == operation.get("parameters")
            if "requestBody" in operation:
                assert documented["requestBody"] == operation["requestBody"]
            security = operation.get("security", [])
            if path.startswith("/v1/auth/"):
                security = [
                    {},
                    *security,
                ]  # Login is public, recovery needs the bearer.
            assert documented.get("security", []) == security
            responses = documented["responses"]
            for status, response in operation["responses"].items():
                assert status in responses
                if status == "422":
                    schema = responses[status]["content"]["application/json"]["schema"]
                    assert schema == {"$ref": "#/components/schemas/ErrorResponse"}
                elif response["content"]["application/json"]["schema"]:
                    assert responses[status]["content"] == response["content"]
    for name, model in live["components"]["schemas"].items():
        if name in {"ValidationError", "HTTPValidationError"}:
            continue
        contract = spec["components"]["schemas"][name]
        assert contract.get("required") == model.get("required")
        if name == "SessionResponse":
            assert "TRUSTED" in contract["properties"]["state"].pop("enum")
        assert contract["properties"] == model["properties"]
