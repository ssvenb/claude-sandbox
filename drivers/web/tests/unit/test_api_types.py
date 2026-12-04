"""drivers/web/api_types.py: the page's types (web/src/api/schema.ts) generated from the API's shapes."""
from support.web import UI


def test_the_pages_types_are_generated_from_the_apis_description_and_current():
    """web/src/api/schema.ts is what api_types.py makes of models.py: a shape changed on one side and
    not the other fails here, in CI, rather than in the page."""
    import api_types
    assert (UI / "src/api/schema.ts").read_text() == api_types.generated(), \
        "web/src/api/schema.ts out of date: run `npm run api-types` in web"


def test_the_type_generator_writes_each_kind_of_schema():
    import api_types
    ts = api_types.ts
    assert ts({"anyOf": [{"type": "string"}, {"type": "null"}]}) == "string | null"
    assert ts({"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "number"}]}}) == "(string | number)[]"
    assert ts({"type": "array", "items": {"$ref": "#/components/schemas/Item"}}) == "Item[]"
    assert ts({"type": "object", "additionalProperties": {"type": "integer"}}) == "Record<string, number>"
    assert ts({"type": "object"}) == "Record<string, unknown>"
    assert ts({}) == "unknown" and ts({"const": "chat", "type": "string"}) == '"chat"'
    assert ts({"enum": ["a", "b"], "type": "string"}) == '"a" | "b"' and ts({"tsType": "Json", "type": "object"}) == "Json"
    out = api_types.interface("Thing", {"description": "A thing.", "required": ["id"], "additionalProperties": True,
                                        "properties": {"id": {"type": "string"}, "odd-name": {"type": "boolean", "description": "Odd."}}})
    assert out == ('/** A thing. */\nexport interface Thing {\n  id: string;\n  /** Odd. */\n  "odd-name"?: boolean;\n'
                   '  [key: string]: unknown;\n}\n')
