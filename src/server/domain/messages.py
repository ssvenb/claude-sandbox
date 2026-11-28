"""What a message carries (pictures, files), checked; and streamed events folded into the ones they belong to."""
import base64

IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
IMAGES, IMAGE_BYTES = 8, 5 << 20  # to a prompt, and each one's size: what the model's API takes


def pictures(images):
    """The pictures pasted into a prompt, checked: each its media type and its bytes in base64."""
    if images is None:
        return []
    if not isinstance(images, list) or len(images) > IMAGES:
        raise ValueError(f"a prompt takes up to {IMAGES} images")
    for p in images:
        if not isinstance(p, dict) or p.get("type") not in IMAGE_TYPES or not isinstance(p.get("data"), str):
            raise ValueError("an image is a PNG, JPEG, GIF or WebP")
        if len(p["data"]) * 3 // 4 > IMAGE_BYTES:
            raise ValueError("an image is at most 5 MB")
        try:
            base64.b64decode(p["data"], validate=True)
        except ValueError:
            raise ValueError("an image's data is base64") from None
    return [{"type": p["type"], "data": p["data"]} for p in images]


FILES, FILE_BYTES = 8, 10 << 20  # files attached to a prompt, and each one's size


def uploads(files):
    """The files attached to a prompt that are not pictures, checked: each its name and its bytes in base64."""
    if files is None:
        return []
    if not isinstance(files, list) or len(files) > FILES:
        raise ValueError(f"a prompt takes up to {FILES} files")
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("data"), str):
            raise ValueError("a file is its name and its data")
        if not f["name"].strip() or "/" in f["name"] or "\\" in f["name"] or "\0" in f["name"] or f["name"] in (".", ".."):
            raise ValueError("a file's name is a plain name, without a folder")
        if len(f["data"]) * 3 // 4 > FILE_BYTES:
            raise ValueError("a file is at most 10 MB")
        try:
            base64.b64decode(f["data"], validate=True)
        except ValueError:
            raise ValueError("a file's data is base64") from None
    return [{"name": f["name"], "data": f["data"]} for f in files]


def tool_label(name, given):
    """A tool call in a few words, for a session's row: what it runs, reads or looks for."""
    given = given if isinstance(given, dict) else {}
    for key in ("description", "command", "file_path", "path", "pattern", "query", "url", "prompt"):
        if isinstance(given.get(key), str) and given[key].strip():
            return f"{name}: {given[key].strip().splitlines()[0]}"[:160]
    return name


def fold(e, events, blocks, tools):
    """A streamed event into the one it belongs to in `events`: text into its block, a tool call's
    input and its result into the call. Returns that event (none for a result without its call)."""
    kind = e["type"]
    if kind in ("delta", "text"):
        block = blocks.get(e.get("id"))
        if block is None:
            block = blocks[e.get("id")] = {**e, "type": "text", "text": ""}
            events.append(block)
        block["text"] = block["text"] + e.get("text", "") if kind == "delta" else e.get("text", "")
        return block
    tool = tools.get(e.get("id"))
    if kind == "tool":
        if tool is None:
            tool = tools[e.get("id")] = dict(e)
            events.append(tool)
        else:
            tool.update(e)
    elif tool is not None:  # its result
        tool.update(output=e.get("output", ""), error=bool(e.get("error")), done=not e.get("partial"))
    return tool
