"""轻量 JSON Schema 校验器（支持 object/string/integer/number/boolean/array 与常见约束）。"""

from __future__ import annotations

from typing import Any


def validate(schema: dict, value: Any, path: str = "$") -> list[str]:
    if not schema:
        return []
    errors: list[str] = []
    expected = schema.get("type")

    if expected == "object":
        if not isinstance(value, dict):
            return [f"{path} 应为 object"]
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key} 为必填项")
        props = schema.get("properties", {})
        for key, item in value.items():
            if key in props:
                errors.extend(validate(props[key], item, f"{path}.{key}"))
        return errors

    if expected == "string":
        if not isinstance(value, str):
            return [f"{path} 应为 string"]
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path} 长度不能小于 {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path} 长度不能超过 {schema['maxLength']}")
    elif expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return [f"{path} 应为 integer"]
    elif expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return [f"{path} 应为 number"]
    elif expected == "boolean":
        if not isinstance(value, bool):
            return [f"{path} 应为 boolean"]
    elif expected == "array":
        if not isinstance(value, list):
            return [f"{path} 应为 array"]
        item_schema = schema.get("items")
        if item_schema:
            for i, item in enumerate(value):
                errors.extend(validate(item_schema, item, f"{path}[{i}]"))
    elif expected is not None:
        return [f"{path} 的 Schema 类型不受支持: {expected}"]

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path} 取值必须是 {schema['enum']} 之一")
    if not isinstance(value, bool) and isinstance(value, (int, float)):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path} 不能小于 {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path} 不能大于 {schema['maximum']}")
    return errors
