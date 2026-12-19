"""Prepare the pinned React package, or test upstream before advancing the pin."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "molsketch.version"
CACHE = ROOT / "frontend/.molsketch"
REPO = "https://github.com/hessammehr/molsketch-cljs.git"


def git(*args, cwd=ROOT):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def build(revision):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        sys.exit("Expected a full Molsketch commit ID")
    CACHE.mkdir(exist_ok=True)
    package = CACHE / revision
    if package.is_dir():
        return package

    env = os.environ.copy()
    for prefix in ("/opt/homebrew", "/usr/local"):
        home = Path(prefix) / "opt/openjdk/libexec/openjdk.jdk/Contents/Home"
        if home.is_dir() and not env.get("JAVA_HOME"):
            env["JAVA_HOME"] = str(home)
            env["PATH"] = f"{home}/bin:{env['PATH']}"

    print(f"Building Molsketch {revision}", flush=True)
    with TemporaryDirectory(dir=CACHE) as tmp:
        git("init", "-q", cwd=tmp)
        git("fetch", "--depth=1", REPO, revision, cwd=tmp)
        git("checkout", "--quiet", "--detach", revision, cwd=tmp)
        subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=tmp, env=env, check=True)
        subprocess.run(["npm", "run", "build:react"], cwd=tmp, env=env, check=True)
        (Path(tmp) / "target/react").rename(package)
    return package


def install():
    package = build(PIN.read_text().strip())
    with TemporaryDirectory(dir=CACHE) as tmp:
        link = Path(tmp) / "react"
        link.symlink_to(package.name)
        link.replace(CACHE / "react")


def update():
    revision = git("ls-remote", "--exit-code", REPO, "refs/heads/master").split()[0]
    package = build(revision)
    # Exercise the candidate in isolation. A failed test must leave the
    # working editor, local data, and pinned revision untouched.
    with TemporaryDirectory() as tmp:
        checkout = Path(tmp)
        for name in git("ls-files", "-z").rstrip("\0").split("\0"):
            target = checkout / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
        (checkout / PIN.name).write_text(revision + "\n")
        shutil.copytree(package, checkout / "frontend/.molsketch" / revision)
        subprocess.run(["make", "test-e2e"], cwd=checkout, check=True)

    with TemporaryDirectory(dir=ROOT) as tmp:
        pin = Path(tmp) / PIN.name
        pin.write_text(revision + "\n")
        pin.replace(PIN)
    print(f"Verified Molsketch {revision}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["update"]:
        update()
    elif not sys.argv[1:]:
        install()
    else:
        sys.exit("usage: molsketch.py [update]")
