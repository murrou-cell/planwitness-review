"""Build one dependency graph of all resources, across modules and stacks, from plan JSON."""
import re

import discover

INDEX = re.compile(r"\[[^\]]*\]")


def references(expression):
    if isinstance(expression, dict):
        yield from expression.get("references", [])
        for key, value in expression.items():
            if key != "references":
                yield from references(value)
    elif isinstance(expression, list):
        for item in expression:
            yield from references(item)


def plain(address):
    """Resource address without count or for_each indexes."""
    return INDEX.sub("", address)


def remote_resources(module):
    for res in module.get("resources", []):
        if res["type"] == "terraform_remote_state":
            yield res
    for child in module.get("child_modules", []):
        yield from remote_resources(child)


class Graph:
    def __init__(self, plans, keys=None):
        self.plans = plans
        self.edges = {}      # (stack, resource) -> {(stack, resource, attribute)}
        self.unlinked = set()
        self.sources = {}
        for stack, plan in plans.items():
            root = plan.get("prior_state", {}).get("values", {}).get("root_module", {})
            for res in remote_resources(root):
                config = res["values"].get("config") or {}
                address = plain(res["address"])
                source = discover.source_stack(stack, config, plans, keys or {})
                if source:
                    self.sources[(stack, address)] = source
                else:
                    self.unlinked.add(f"{stack}: {address}")
        for stack, plan in plans.items():
            self._walk(stack, plan.get("configuration", {}).get("root_module", {}), "", {})

    def _walk(self, stack, module, prefix, variables):
        for res in module.get("resources", []):
            if res["mode"] != "managed":
                continue
            node = (stack, prefix + res["address"])
            targets = self.edges.setdefault(node, set())
            for attribute, expression in list(res.get("expressions", {}).items()) + [("depends_on", {
                    "references": res.get("depends_on", [])})]:
                for ref in references(expression):
                    for target in self._resolve(stack, module, prefix, variables, ref):
                        if target != node:
                            targets.add((*target, attribute))
        for name, call in module.get("module_calls", {}).items():
            passed = {var: {t for ref in references(expr)
                            for t in self._resolve(stack, module, prefix, variables, ref)}
                      for var, expr in call.get("expressions", {}).items()}
            self._walk(stack, call.get("module", {}), f"{prefix}module.{name}.", passed)

    def _resolve(self, stack, module, prefix, variables, ref, depth=0):
        """Turn one reference into the resources behind it."""
        if depth > 20:
            return
        parts = plain(ref).split(".")
        if parts[0] == "var" and len(parts) > 1:
            yield from variables.get(parts[1], ())
        elif parts[0] == "module" and len(parts) > 2:
            child = module.get("module_calls", {}).get(parts[1], {}).get("module", {})
            output = child.get("outputs", {}).get(parts[2], {})
            call = module["module_calls"][parts[1]] if child else {}
            passed = {var: {t for r in references(e) for t in self._resolve(stack, module, prefix, variables, r)}
                      for var, e in call.get("expressions", {}).items()}
            for inner in references(output.get("expression", {})):
                yield from self._resolve(stack, child, f"{prefix}module.{parts[1]}.", passed, inner, depth + 1)
        elif parts[0] == "data" and len(parts) > 4 and parts[1] == "terraform_remote_state":
            source = self.sources.get((stack, prefix + ".".join(parts[:3])))
            if source:
                root = self.plans[source].get("configuration", {}).get("root_module", {})
                output = root.get("outputs", {}).get(parts[4], {})
                for inner in references(output.get("expression", {})):
                    yield from self._resolve(source, root, "", {}, inner, depth + 1)
        elif len(parts) > 1 and parts[0] not in ("data", "local", "each", "count", "path", "self", "terraform"):
            yield (stack, prefix + ".".join(parts[:2]))

    def dependents(self, node):
        """Resources that read this one, with the attribute they read it into."""
        for consumer, targets in self.edges.items():
            for stack, address, attribute in targets:
                if (stack, address) == node:
                    yield consumer, attribute
