"""不依赖 pip 的 wheel 安装器：走 PyPI JSON API 下载 wheel，直接解压进 site-packages。

为什么需要它：这台机器上 pip 的依赖解析与单包安装都慢到不可用（一次 `--no-deps`
安装也要十分钟量级），而 `urllib` 直连 PyPI 只需零点几秒。评测只需要"能 import"，
不需要 pip 的安装数据库，所以直接铺 wheel 是可接受的取舍。

用法：
    python scripts/install_wheels.py --site <site-packages> [--seed openai ...] [--no-deps]

默认会顺着 requires_dist 递归补齐依赖（忽略版本约束与 extra 标记），
装完打印每个包的版本，并把清单写到 install-manifest.json。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

API = "https://pypi.org/pypi/{name}/json"
API_VERSION = "https://pypi.org/pypi/{name}/{version}/json"
TIMEOUT = 60
REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*([^;]*)(?:;.*)?$")


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "agent-evals-installer"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def pick_wheel(files: list[dict]) -> dict | None:
    """按 cp312-win_amd64 > abi3-win_amd64 > py3-none-any > 其他 win_amd64 的顺序挑一个 wheel。"""
    wheels = [item for item in files if item.get("packagetype") == "bdist_wheel"]
    if not wheels:
        return None

    def rank(item: dict) -> tuple[int, int]:
        name = item["filename"].lower()
        if "cp312" in name and "win_amd64" in name:
            return (0, len(name))
        if "abi3" in name and "win_amd64" in name:
            return (1, len(name))
        if "py3-none-any" in name or "py2.py3-none-any" in name:
            return (2, len(name))
        if "win_amd64" in name:
            return (3, len(name))
        return (9, len(name))

    wheels.sort(key=rank)
    best = wheels[0]
    return best if rank(best)[0] < 9 else None


def requirement_name(text: str) -> str | None:
    match = REQUIREMENT.match(text)
    if not match:
        return None
    if "extra ==" in text or "extra==" in text:
        return None
    return match.group(1)


def install_wheel(url: str, site: Path) -> None:
    target = site / Path(url).name
    request = urllib.request.Request(url, headers={"User-Agent": "agent-evals-installer"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        payload = response.read()
    target.write_bytes(payload)
    try:
        with zipfile.ZipFile(target) as archive:
            archive.extractall(site)
    finally:
        target.unlink(missing_ok=True)
    # wheel 里的 *.data/purelib|platlib 内容应当落在 site-packages 根下
    for data_dir in list(site.glob("*.data")):
        for sub in ("purelib", "platlib"):
            source = data_dir / sub
            if source.is_dir():
                for item in source.iterdir():
                    item.replace(site / item.name)
        for leftover in sorted(data_dir.rglob("*"), reverse=True):
            if leftover.is_file():
                leftover.unlink()
            elif leftover.is_dir():
                leftover.rmdir()
        data_dir.rmdir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--site", required=True, help="目标 site-packages 目录")
    parser.add_argument("--seed", nargs="*", default=[], help="要安装的包名")
    parser.add_argument("--no-deps", action="store_true", help="不递归安装依赖")
    parser.add_argument("--pin", nargs="*", default=[], help="固定版本，写成 name==version")
    parser.add_argument("--manifest", default="install-manifest.json")
    arguments = parser.parse_args(argv)

    site = Path(arguments.site).resolve()
    site.mkdir(parents=True, exist_ok=True)

    pins: dict[str, str] = {}
    for entry in arguments.pin:
        if "==" not in entry:
            raise SystemExit(f"--pin 需要写成 name==version，收到：{entry}")
        name, _, version = entry.partition("==")
        pins[name.strip().lower().replace("_", "-")] = version.strip()

    installed: dict[str, str] = {}
    skipped: dict[str, str] = {}
    queue = list(arguments.seed)
    seen: set[str] = set()

    while queue:
        name = queue.pop(0)
        key = name.lower().replace("_", "-")
        if key in seen:
            continue
        seen.add(key)
        pinned = pins.get(key)
        url = API_VERSION.format(name=name, version=pinned) if pinned else API.format(name=name)
        try:
            data = fetch_json(url)
        except urllib.error.HTTPError as error:
            skipped[name] = f"HTTP {error.code}"
            continue
        except Exception as error:  # 网络抖动不该中断整批安装
            skipped[name] = f"{type(error).__name__}: {error}"
            continue

        version = data["info"]["version"]
        wheel = pick_wheel(data.get("urls", []))
        if wheel is None:
            skipped[name] = f"no compatible wheel for {version}"
            continue

        try:
            install_wheel(wheel["url"], site)
        except Exception as error:
            skipped[name] = f"install failed: {type(error).__name__}: {error}"
            continue

        installed[name] = version
        print(f"installed {name} {version}", flush=True)

        if not arguments.no_deps:
            for requirement in data["info"].get("requires_dist") or []:
                dependency = requirement_name(requirement)
                if dependency and dependency.lower().replace("_", "-") not in seen:
                    queue.append(dependency)

    Path(arguments.manifest).write_text(
        json.dumps({"installed": installed, "skipped": skipped}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\ninstalled {len(installed)} packages, skipped {len(skipped)}")
    for name, reason in sorted(skipped.items()):
        print(f"  skipped {name}: {reason}")
    print(f"manifest: {Path(arguments.manifest).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
