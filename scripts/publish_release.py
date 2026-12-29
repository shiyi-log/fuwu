"""Publish the verified CD artifacts, resuming only a matching, intact draft."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


REPO = "shiyi-work/fuwu"
API = f"repos/{REPO}/releases"


def gh(*args):
    return subprocess.check_output(["gh", *args])


def remote_tag(tag, revision):
    """Check both the remote tag object and its peeled commit, including on retry."""
    ref = f"refs/tags/{tag}"
    peeled = ref + "^{}"
    output = subprocess.check_output([
        "git", "ls-remote", "--exit-code", "--tags", f"https://github.com/{REPO}.git", ref, peeled,
    ], text=True)
    refs = {name: oid for oid, name in (line.split() for line in output.splitlines())}
    if ref not in refs or refs.get(peeled, refs[ref]) != revision:
        raise ValueError("Remote tag does not point to the verified commit")
    return refs[ref]


def asset_snapshot(item):
    return sorted((a["id"], a["name"], a["state"], a["digest"]) for a in item["assets"])


def publish(tag, revision):
    if os.environ.get("GITHUB_REPOSITORY") != REPO:
        raise ValueError("Only the authoritative repository may publish")
    if not re.fullmatch(r"v[0-9]\.[0-9]\.[0-9]", tag) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected a version tag and a full commit SHA")
    notes = Path("docs/releases") / f"{tag[1:]}.md"
    body = notes.read_text(encoding="utf-8").strip()
    dist = Path("dist")
    packages = [f"fuwu-{revision}.tar.gz", f"fuwu-update-{tag[1:]}.tar.gz"]
    expected = set(packages) | {"SHA256SUMS"}
    if {p.name for p in dist.iterdir()} != expected or not body:
        raise ValueError("Unexpected release inputs")
    digests = {name: hashlib.sha256((dist / name).read_bytes()).hexdigest() for name in expected}
    if (dist / "SHA256SUMS").read_text().splitlines() != [f"{digests[n]}  {n}" for n in packages]:
        raise ValueError("Invalid release checksums")

    def releases():
        pages = json.loads(gh("api", "--paginate", "--slurp", f"{API}?per_page=100"))
        return [item for page in pages for item in page]

    def draft(items):
        matches = [item for item in items if item["tag_name"] == tag]
        if not matches:
            return None
        item, = matches
        if (not item["draft"] or item["prerelease"] or item["name"] != tag
                or item["target_commitish"] != revision
                or (item["body"] or "").replace("\r\n", "\n").strip() != body):
            raise ValueError("Refusing to modify a published or mismatched release")
        return item

    def verify_assets(item):
        seen = set()
        for asset in item["assets"]:
            name = asset["name"]
            if name not in expected or name in seen or asset["state"] != "uploaded":
                raise ValueError("Unexpected draft asset")
            data = gh("api", "-H", "Accept: application/octet-stream", f"{API}/assets/{asset['id']}")
            if (asset["digest"] != "sha256:" + digests[name]
                    or hashlib.sha256(data).hexdigest() != digests[name]):
                raise ValueError("Draft asset differs from the verified build")
            seen.add(name)
        return seen

    tag_object = remote_tag(tag, revision)
    item = draft(releases())
    if item is None:
        gh("release", "create", tag, "--repo", REPO, "--draft", "--verify-tag",
           "--target", revision, "--title", tag, "--notes-file", str(notes))
        item = draft(releases())
    if item is None:
        raise ValueError("Draft is not visible")
    missing = expected - verify_assets(item)
    for name in sorted(missing):
        # Pin the upload to the verified ID, even if the tag gets another draft.
        target = draft(releases())
        if target is None or target["id"] != item["id"] or asset_snapshot(target) != asset_snapshot(item):
            raise ValueError("Draft changed before upload")
        if remote_tag(tag, revision) != tag_object:
            raise ValueError("Remote tag changed before upload")
        url = f"https://uploads.github.com/{API}/{item['id']}/assets?name={name}"
        result = gh("api", "--method", "POST", url, "-H", "Content-Type: application/octet-stream",
                    "--input", str(dist / name))
        asset = json.loads(result)
        if (asset["name"] != name or asset["state"] != "uploaded"
                or asset["digest"] != "sha256:" + digests[name]):
            raise ValueError("Upload did not match the verified build")
        item["assets"].append(asset)
    current = draft(releases())
    if (current is None or current["id"] != item["id"] or asset_snapshot(current) != asset_snapshot(item)
            or verify_assets(current) != expected):
        raise ValueError("Draft changed or is incomplete")
    if remote_tag(tag, revision) != tag_object:
        raise ValueError("Remote tag changed during verification")
    final = releases()
    latest = draft(final)
    if latest is None or latest["id"] != current["id"] or asset_snapshot(latest) != asset_snapshot(current):
        raise ValueError("Draft changed during asset verification")
    # A delayed retry must not promote an older release over a newer stable one.
    version = tuple(map(int, tag[1:].split(".")))
    newer = any(
        not entry["draft"] and not entry["prerelease"]
        and re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", entry["tag_name"])
        and tuple(map(int, entry["tag_name"][1:].split("."))) > version
        for entry in final
    )
    make_latest = "false" if newer else "legacy"
    gh("api", "--method", "PATCH", f"{API}/{item['id']}", "-F", "draft=false", "-f", f"make_latest={make_latest}")


if __name__ == "__main__":
    publish(os.environ["RELEASE_TAG"], os.environ["SOURCE_SHA"])
