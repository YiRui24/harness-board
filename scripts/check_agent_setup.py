"""Offline, read-only checks for explicitly selected agent configuration files."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import tomllib


class InvalidInput(Exception):
    """Messages must not include user-supplied content."""


def load_skill(folder):
    try:
        import yaml
    except ImportError:
        raise InvalidInput("检查技能需要 PyYAML") from None
    path = folder / "SKILL.md"
    if folder.is_symlink() and not folder.exists():
        return None, "broken-link"
    if path.is_symlink() and not path.exists():
        return None, "broken-link"
    if not path.is_file():
        return None, "missing-file"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "---":
        return None, "missing-header"
    try:
        end = lines.index("---", 1)
        header = yaml.safe_load("\n".join(lines[1:end]))
    except (ValueError, yaml.YAMLError, RecursionError):
        return None, "invalid-header"
    if not isinstance(header, dict) or not all(
        isinstance(header.get(k), str) and header[k].strip()
        for k in ("name", "description")
    ):
        return None, "missing-metadata"
    return header["name"].strip(), "ok"


def skill_rows(folders):
    entries = [load_skill(folder) for folder in folders]
    counts = Counter(name for name, _ in entries if name)
    for index, (name, state) in enumerate(entries, 1):
        if name and counts[name] > 1:
            state = "shared-name"
        yield {"skill": index, "state": state,
               "names_lost": int(bool(name) and counts[name] == 1)}


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise InvalidInput("JSON 中有重复字段")
        obj[key] = value
    return obj


def mcp_rows(path):
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".toml":
        data = tomllib.loads(raw)
        key = "mcp_servers"
    elif path.suffix.lower() == ".json":
        data = json.loads(raw, object_pairs_hook=unique_keys)
        key = "mcpServers"
    else:
        raise InvalidInput("MCP 配置仅支持 JSON 或 TOML")
    if not isinstance(data, dict) or not isinstance(data.get(key), dict):
        raise InvalidInput("找不到服务注册表")
    flags = []
    for server in data[key].values():
        if not isinstance(server, dict):
            raise InvalidInput("服务条目应为对象")
        on, off = server.get("enabled", True), server.get("disabled", False)
        if not isinstance(on, bool) or not isinstance(off, bool):
            raise InvalidInput("服务开关应为布尔值")
        if "enabled" in server and "disabled" in server and on == off:
            raise InvalidInput("服务开关互相冲突")
        flags.append(on and not off)
    total = sum(flags)
    return [{"entry": i, "enabled": on, "before": total, "after": total - int(on)}
            for i, on in enumerate(flags, 1)]


def rule_rows(paths, checks):
    # Count matching lines, not occurrences. Two matches on one line disappear together.
    lines = [(i, n, line) for i, path in enumerate(paths, 1)
             for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1)]
    for index, needle in enumerate(checks, 1):
        if not needle.strip():
            raise InvalidInput("检查短语不能为空")
        matches = [(i, n) for i, n, line in lines if needle in line]
        yield {"check": index, "locations": matches, "matches_before": len(matches),
               "matches_after_one_removal": max(0, len(matches) - 1)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", type=Path, action="append", default=[], help="单个技能目录，可重复")
    parser.add_argument("--mcp", type=Path, action="append", default=[], help="一个宿主的配置，可重复")
    parser.add_argument("--rules", type=Path, action="append", default=[], help="规则文件，可重复")
    parser.add_argument("--require", action="append", default=[], help="核对指定短语，可重复")
    args = parser.parse_args(argv)
    if not (args.skill or args.mcp or args.rules) or bool(args.rules) != bool(args.require):
        parser.error("请指定输入，规则文件须与检查短语一起使用")
    try:
        report = {"skills": list(skill_rows(args.skill)),
                  "mcp": [mcp_rows(path) for path in args.mcp],
                  "rules": list(rule_rows(args.rules, args.require))}
    except InvalidInput as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError):
        print("无法读取或解析输入，请在本机检查格式和访问权限。", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    issues = any(s["state"] != "ok" for s in report["skills"])
    return int(issues or any(not r["matches_before"] for r in report["rules"]))


if __name__ == "__main__":
    raise SystemExit(main())
