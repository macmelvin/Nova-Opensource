"""Checks values against the parts of JSON Schema that MCP tools use.

Anything it does not understand counts as a failure, so a tool with an unusual schema
cannot be run rather than being run unchecked. `pattern` and `format` are not enforced.
"""
MAX_DEPTH = 8
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}
UNSUPPORTED = ("not", "if", "patternProperties", "dependentSchemas", "prefixItems", "contains")


def problems(value, schema, root=None, path="value", depth=0):
    """A list of what is wrong; empty means the value fits."""
    root = schema if root is None else root
    if depth > MAX_DEPTH or not isinstance(schema, dict):
        return ["%s: the tool's description of it can't be checked" % path]
    if any(key in schema for key in UNSUPPORTED):
        return ["%s: the tool uses a rule NOVA can't check" % path]

    def check(v, s, p):
        return problems(v, s, root, p, depth + 1)

    if "$ref" in schema:
        parts = str(schema["$ref"]).split("/")
        target = root.get(parts[1], {}).get(parts[2]) if len(parts) == 3 and parts[0] == "#" else None
        return check(value, target, path)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            if not any(not check(value, option, path) for option in schema[key]):
                return ["%s: not an allowed kind of value" % path]
    found = []
    for part in schema.get("allOf", []):
        found += check(value, part, path)
    wanted = schema.get("type")
    if wanted is not None:
        kinds = wanted if isinstance(wanted, list) else [wanted]
        if not any(_is(value, kind) for kind in kinds):
            return found + ["%s: should be %s" % (path, " or ".join(map(str, kinds)))]
    if "enum" in schema and value not in schema["enum"]:
        found.append("%s: should be one of %s" % (path, ", ".join(map(str, schema["enum"]))[:200]))
    if "const" in schema and value != schema["const"]:
        found.append("%s: has a fixed value" % path)
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", 10_000):
            found.append("%s: wrong length" % path)
    if type(value) in (int, float):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            found.append("%s: out of range" % path)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 1000):
            found.append("%s: wrong number of items" % path)
        if "items" in schema:
            for index, item in enumerate(value[:1000]):
                found += check(item, schema["items"], "%s[%d]" % (path, index))
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        found += ["%s: is required" % name for name in schema.get("required", []) if name not in value]
        extra = schema.get("additionalProperties")
        for name, item in value.items():
            if name in properties:
                found += check(item, properties[name], str(name))
            elif isinstance(extra, dict):
                found += check(item, extra, str(name))
            elif extra is not True and "properties" in schema:
                found.append("%s: not something this tool accepts" % str(name)[:50])
    return found


def _is(value, kind):
    if kind == "integer":
        return type(value) is int
    if kind == "number":
        return type(value) in (int, float)
    return kind in TYPES and type(value) is TYPES[kind]
