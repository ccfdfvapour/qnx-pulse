"""Static mkifs buildfile inspection; never executes a script or host command.

ELF DT_NEEDED and service contracts are supplied as an explicit manifest. A
buildfile alone cannot prove an executable's ABI dependencies or device names.
"""
import posixpath
import re
import shlex

from .models import Finding

INTERNAL = {"display_msg", "procmgr_symlink", "reopen", "waitfor", "sched_aps"}
MAX_BUILD_BYTES = 1_048_576


class BuildError(ValueError):
    pass


def inspect_build(text: str, manifest: dict | None = None) -> dict:
    if len(text.encode("utf-8")) > MAX_BUILD_BYTES:
        raise BuildError("buildfile exceeds 1 MiB")
    manifest = {} if manifest is None else manifest
    if not isinstance(manifest, dict):
        raise BuildError("manifest must map binary/library basenames to dependency objects")
    for name, value in manifest.items():
        if not isinstance(name, str) or not isinstance(value, dict):
            raise BuildError("manifest entries must be dependency objects")
        if set(value) - {"needed", "requires", "provides", "daemon"}:
            raise BuildError(f"unknown manifest fields for {name}")
        for field in ("needed", "requires", "provides"):
            if field in value and (not isinstance(value[field], list) or not all(isinstance(x, str) for x in value[field])):
                raise BuildError(f"manifest {name}.{field} must be a string array")
        if "daemon" in value and not isinstance(value["daemon"], bool):
            raise BuildError(f"manifest {name}.daemon must be boolean")
    entries, commands, findings, warnings, bootstrap = [], [], [], [], []
    block = None
    attrs = ""
    path_env = ["/proc/boot", "/bin", "/sbin", "/usr/bin", "/usr/sbin"]
    lib_env = ["/proc/boot", "/lib", "/usr/lib"]

    def issue(kind, severity, title, detail, line, recommendation, **evidence):
        findings.append(Finding(id=f"boot-{len(findings) + 1:03d}", kind=kind, severity=severity,
                                title=title, detail=detail, recommendation=recommendation,
                                evidence=dict(line=line, **evidence)).model_dump())

    for lineno, raw in enumerate(text.splitlines(), 1):
        if block == "inline":
            # mkifs copies inline bodies verbatim; shell quoting/comments do not
            # apply to file contents (which may themselves contain JSON or code).
            if raw.strip() == "}":
                block = None
            continue
        lexer = shlex.shlex(raw, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = "#"
        try:
            tokens = list(lexer)
        except ValueError as exc:
            raise BuildError(f"line {lineno}: {exc}") from exc
        line = " ".join(tokens).strip()
        if not line:
            continue
        if line == "}":
            if block is None:
                raise BuildError(f"line {lineno}: unexpected closing brace")
            block = None
            continue
        local_attrs = []
        while line.startswith("["):
            closing = line.find("]")
            if closing == -1:
                raise BuildError(f"line {lineno}: unclosed attribute")
            local_attrs.append(line[1:closing])
            line = line[closing + 1:].strip()
        attr = " ".join(local_attrs)
        if not line:
            attrs = attr
            continue
        if block is None and re.search(r"=\s*\{$", line):
            if "+script" in (attr or attrs):
                block = "script"
            elif "virtual=" in attr or "bootstrap" in line or line.split("=")[0].strip() in (".boot", "boot"):
                block = "bootstrap"
            else:
                block = "inline"
                target = line.split("=", 1)[0].strip()
                entries.append(dict(path=target if target.startswith("/") else "/proc/boot/" + target,
                                    source="<inline>", type="file", optional=False, line=lineno))
            continue
        if "PATH=" in line or "LD_LIBRARY_PATH=" in line:
            for token in tokens:
                if token.startswith("PATH="):
                    path_env = token.split("=", 1)[1].split(":")
                elif token.startswith("LD_LIBRARY_PATH="):
                    lib_env = token.split("=", 1)[1].split(":")
        if block == "bootstrap":
            bootstrap.append(dict(line=lineno, command=line))
            continue
        if block == "script":
            # Re-tokenize the unquoted original after stripping attributes, retaining
            # quoted arguments so messages containing spaces stay a single value.
            original = re.sub(r"^(\s*\[[^]]*\])*\s*", "", raw).strip()
            parts = shlex.split(original, comments=True)
            background = bool(parts and parts[-1] == "&")
            if background:
                parts.pop()
            while parts and re.match(r"^[A-Za-z_]\w*=", parts[0]):
                parts.pop(0)
            if not parts:
                continue
            commands.append(dict(line=lineno, executable=parts[0], args=parts[1:],
                                 background=background, attributes=attr or attrs, command=original))
            continue
        full_attrs = attr or attrs
        if "=" in line:
            target, source = [p.strip() for p in line.split("=", 1)]
        else:
            target, source = posixpath.basename(line), line
        if not target or not source:
            raise BuildError(f"line {lineno}: incomplete file mapping")
        target = target if target.startswith("/") else "/proc/boot/" + target
        entries.append(dict(path=posixpath.normpath(target), source=source,
                            type="link" if "type=link" in full_attrs else "directory" if "type=dir" in full_attrs else "file",
                            optional="+optional" in full_attrs, line=lineno))
    if block is not None:
        raise BuildError(f"unclosed {block} block")
    files = {entry["path"]: entry for entry in entries}

    def resolve(path, seen=None):
        seen = set() if seen is None else seen
        if path in seen:
            return False
        entry = files.get(path)
        if not entry or entry["optional"]:
            return False
        if entry["type"] != "link":
            return True
        destination = entry["source"]
        if not destination.startswith("/"):
            destination = posixpath.join(posixpath.dirname(path), destination)
        return resolve(posixpath.normpath(destination), seen | {path})

    def available(name, search):
        return resolve(name) if name.startswith("/") else any(resolve(posixpath.join(folder, name)) for folder in search)

    # Runtime symlinks are interpreted in script order below, not before commands.
    ready, started, provided_by, waits, dependency_edges = set(), set(), {}, [], []
    for command in commands:
        base = posixpath.basename(command["executable"])
        contract = manifest.get(base, {})
        for resource in contract.get("provides", []):
            provided_by.setdefault(resource, []).append(command["line"])
    for command in commands:
        name, args, line = command["executable"], command["args"], command["line"]
        base = posixpath.basename(name)
        if base == "procmgr_symlink" and len(args) >= 2:
            target, dest = args[:2]
            files[dest] = dict(path=dest, source=target, type="link", optional=False, line=line)
            continue
        if base in ("waitfor", "reopen"):
            resource = args[0] if args else "/dev/console"
            wait = dict(resource=resource, line=line, timeout=args[1] if len(args) > 1 else "5", provider_lines=provided_by.get(resource, []))
            waits.append(wait)
            if resource not in started and not available(resource, ["/"]):
                later = [n for n in provided_by.get(resource, []) if n > line]
                issue("boot_dependency", "error" if later else "warning", f"Wait has no earlier provider: {resource}",
                      "Provider starts after the wait." if later else "No declared provider or image file; external hardware may supply this path.",
                      line, "Start the resource manager before waitfor, then start its consumers; declare external service contracts in the manifest.", resource=resource, provider_lines=provided_by.get(resource, []))
            ready.add(resource)
            continue
        if base in INTERNAL:
            continue
        if not available(name, path_env):
            issue("boot_missing_executable", "error", f"Executable absent from IFS: {base}",
                  f"{name} cannot be resolved in the declared PATH.", line,
                  "Include the executable at its target path or correct PATH; files supplied by later mounts need separate verification.", executable=name)
        contract = manifest.get(base)
        if contract is None:
            warnings.append(f"No ELF/service manifest for {base}; library and device dependencies are unverified.")
            contract = {}
        for resource in contract.get("requires", []):
            dependency_edges.append(dict(consumer=base, resource=resource, line=line, providers=provided_by.get(resource, [])))
            if resource not in ready and not available(resource, ["/"]):
                issue("boot_dependency", "error", f"Unsynchronized boot dependency: {base} → {resource}",
                      "Consumer starts without a preceding waitfor/reopen for its declared resource.", line,
                      f"Start the provider, add waitfor {resource} with a bounded timeout, then launch {base}.", consumer=base, resource=resource)
        if contract.get("daemon") and not command["background"]:
            issue("boot_foreground_daemon", "error", f"Foreground daemon stalls boot: {base}",
                  "A manifest-declared persistent process prevents subsequent script commands from running.", line,
                  f"Launch {base} with & and synchronize its provided resources using waitfor.")
        started.update(contract.get("provides", []))
    # Check recursive, explicit DT_NEEDED contracts for every required image file.
    checked = set()

    def check_libraries(name, line, chain):
        if name in chain:
            return  # Dynamic linkers can resolve mutual library dependencies.
        if name in checked:
            return
        checked.add(name)
        for library in manifest.get(name, {}).get("needed", []):
            if not available(library, lib_env):
                issue("boot_missing_library", "error", f"Missing shared library: {library}",
                      f"{' → '.join(chain + [name, library])} is not guaranteed present on LD_LIBRARY_PATH.", line,
                      f"Include {library} and its SONAME symlink in the IFS or correct LD_LIBRARY_PATH; obtain dependencies from the target ELF DT_NEEDED table.", library=library, chain=chain + [name, library])
            else:
                check_libraries(library, line, chain + [name])
    for entry in entries:
        if entry["type"] == "file" and not entry["optional"]:
            check_libraries(posixpath.basename(entry["path"]), entry["line"], [])
    if not manifest:
        warnings.append("No dependency manifest: shared-library and service coverage is unknown. No ELF dependencies are guessed.")
    if not commands:
        warnings.append("No inline [+script] block found; external script contents cannot be inspected.")
    return dict(entries=entries, commands=commands, bootstrap=bootstrap, waits=waits,
                dependency_edges=dependency_edges, findings=findings, warnings=warnings,
                coverage=dict(manifest_entries=len(manifest), script_commands=len(commands),
                              verified_binaries=sorted(checked)), path=path_env, library_path=lib_env)
