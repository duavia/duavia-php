from .shape import require


def validate(masks, fields):
    require(type(masks) is dict and masks.keys() <= set(fields) - {"id"}, "invalid-mask")
    for spec in masks.values():
        require(type(spec) is dict and (spec == {"op": "redact"} or set(spec) == {"op", "keep"}
                and spec["op"] == "mask" and type(spec["keep"]) is int and 1 <= spec["keep"] <= 16), "invalid-mask")
    return masks


def apply(masks, data):
    if not masks:
        return data
    result = data.copy()
    for name in masks.keys() & data.keys():
        value = data[name]
        if value is not None:
            keep = masks[name].get("keep", 0)
            text = str(value)
            result[name] = "***" + (text[-keep:] if keep and len(text) > keep else "")
    return result
