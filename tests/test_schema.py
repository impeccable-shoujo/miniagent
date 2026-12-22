from __future__ import annotations

from miniagent.schema import validate

SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 2, "maxLength": 5},
        "count": {"type": "integer", "minimum": 1, "maximum": 10},
        "mode": {"type": "string", "enum": ["a", "b"]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "ratio": {"type": "number"},
        "flag": {"type": "boolean"},
    },
    "required": ["name"],
}


def test_valid_object_passes():
    assert validate(SCHEMA, {"name": "abc", "count": 3, "mode": "a", "tags": ["x"], "ratio": 1.5, "flag": True}) == []


def test_missing_required():
    errors = validate(SCHEMA, {"count": 1})
    assert any("name" in e and "必填" in e for e in errors)


def test_wrong_type():
    errors = validate(SCHEMA, {"name": 123})
    assert errors and "string" in errors[0]
    assert validate(SCHEMA, {"name": "ab", "count": True})  # bool 不能冒充 integer
    assert validate(SCHEMA, {"name": "ab", "tags": "not-list"})


def test_enum_violation():
    errors = validate(SCHEMA, {"name": "ab", "mode": "c"})
    assert any("enum" in e or "之一" in e for e in errors)


def test_numeric_range_and_length():
    assert validate(SCHEMA, {"name": "a"})  # minLength
    assert validate(SCHEMA, {"name": "abcdef"})  # maxLength
    assert validate(SCHEMA, {"name": "ab", "count": 0})  # minimum
    assert validate(SCHEMA, {"name": "ab", "count": 11})  # maximum
    assert validate(SCHEMA, {"name": "ab", "count": 5}) == []


def test_array_items_validation():
    errors = validate(SCHEMA, {"name": "ab", "tags": ["ok", 1]})
    assert any("tags[1]" in e for e in errors)
    assert validate({"type": "object", "properties": {"x": {"type": "string"}}}, "not-object")
