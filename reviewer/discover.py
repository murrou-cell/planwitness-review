"""Find Terraform stacks in any repository and the order they depend on each other."""
import re
from pathlib import Path

BLOCK = re.compile(r'^\s*(backend|provider)\s+"', re.M)
REMOTE = re.compile(r'data\s+"terraform_remote_state"\s+"[^"]+"\s*\{(.*?)\n\}', re.S)
SETTING = re.compile(r'\b(path|key)\s*=\s*"([^"]+)"')
BACKEND_KEY = re.compile(r'backend\s+"(?:s3|gcs|azurerm)"\s*\{[^}]*?\b(?:key|prefix)\s*=\s*"([^"]+)"', re.S)


def text(directory):
    return "\n".join(p.read_text() for p in sorted(directory.glob("*.tf")))


def stacks(root):
    """Map stack name to directory: every directory that declares a provider or a backend."""
    root = Path(root).resolve()
    found = {}
    for tf in root.rglob("*.tf"):
        directory = tf.parent
        if any(part.startswith(".") for part in directory.relative_to(root).parts):
            continue
        if BLOCK.search(tf.read_text()):
            name = "__".join(directory.relative_to(root).parts) or root.name
            found[name] = directory
    return dict(sorted(found.items()))


def all_stacks(repos):
    """Stack names across every repository folder under repos."""
    return {name for folder in Path(repos).iterdir() if folder.is_dir() and not folder.name.startswith(".")
            for name in stacks(folder)}


def backend_keys(found):
    return {m.group(1): name for name, d in found.items() for m in BACKEND_KEY.finditer(text(d))}


def source_stack(consumer, config, names, keys):
    """Which stack does a remote state config point at? None if it cannot be told."""
    if "path" in config:
        parts = consumer.split("__")
        for piece in config["path"].split("/")[:-1]:
            if piece == "..":
                parts = parts[:-1]
            elif piece not in (".", ""):
                parts.append(piece)
        name = "__".join(parts)
        return name if name in names else None
    key = config.get("key") or config.get("prefix") or ""
    if key in keys:
        return keys[key]
    segments = "__".join(key.split("/")[:-1])
    matches = [n for n in names if segments == n or segments.endswith("__" + n)]
    return max(matches, key=len) if matches else None


def ordered(found):
    """Stack names with every stack after the ones whose state it reads."""
    keys = backend_keys(found)
    needs = {}
    for name, directory in found.items():
        needs[name] = set()
        for block in REMOTE.finditer(text(directory)):
            source = source_stack(name, dict(SETTING.findall(block.group(1))), found, keys)
            if source and source != name:
                needs[name].add(source)
    result = []
    while needs:
        ready = sorted(n for n, deps in needs.items() if not deps - set(result))
        if not ready:
            raise ValueError(f"circular remote state between: {', '.join(sorted(needs))}")
        result += ready
        for name in ready:
            del needs[name]
    return result
