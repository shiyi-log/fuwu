"""Exercise publication with an in-memory GitHub release and local sample artifacts."""
import hashlib
import json
from pathlib import Path

import pytest

from scripts import publish_release as release


TAG = "v1.2.3"
REV = "a" * 40


@pytest.fixture
def draft(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", release.REPO)
    notes = Path("docs/releases/1.2.3.md")
    notes.parent.mkdir(parents=True)
    notes.write_text("Release notes\n")
    dist = Path("dist")
    dist.mkdir()
    sums = []
    for name in (f"fuwu-{REV}.tar.gz", "fuwu-update-1.2.3.tar.gz"):
        data = name.encode()
        (dist / name).write_bytes(data)
        sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
    (dist / "SHA256SUMS").write_text("".join(sums))
    item = {}
    uploads = []
    remote = {}

    def gh(*args):
        if args[:2] == ("api", "--paginate"):
            return json.dumps([[], [item] if item else []])
        if args[:2] == ("release", "create"):
            assert not item and "--draft" in args and "--verify-tag" in args
            item.update(id=42, tag_name=TAG, name=TAG, target_commitish=REV,
                        body="Release notes", draft=True, prerelease=False, assets=[])
        elif args[:3] == ("api", "--method", "POST"):
            path = Path(args[-1])
            assert args[3] == f"https://uploads.github.com/{release.API}/42/assets?name={path.name}"
            assert item["id"] == 42 and item["draft"] and path.name not in remote
            uploads.append(path.name)
            data = path.read_bytes()
            remote[path.name] = data
            asset = dict(name=path.name, state="uploaded", id=path.name,
                         digest="sha256:" + hashlib.sha256(data).hexdigest())
            item["assets"].append(asset)
            return json.dumps(asset)
        elif args[:2] == ("api", "-H"):
            return remote[args[-1].split("/")[-1]]
        else:
            assert args[:4] == ("api", "--method", "PATCH", release.API + "/42")
            assert "draft=false" in args
            assert args[-1] in ("make_latest=legacy", "make_latest=false")
            item["draft"] = False

    def ls_remote(args, *, text):
        ref = "refs/tags/" + TAG
        assert args[-2:] == [ref, ref + "^{}"] and text
        return f"{'c' * 40}\t{ref}\n{REV}\t{ref}^{{}}\n"

    monkeypatch.setattr(release.subprocess, "check_output", ls_remote)
    monkeypatch.setattr(release, "gh", gh)
    return item, uploads, remote


def partial_upload():
    release.gh("release", "create", TAG, "--draft", "--verify-tag")
    release.gh("api", "--method", "POST", f"https://uploads.github.com/{release.API}/42/assets?name=SHA256SUMS",
               "--input", "dist/SHA256SUMS")


def test_resume_after_failed_readback(draft, monkeypatch):
    item, uploads, remote = draft
    gh = release.gh

    def bad_read(*args):
        return b"truncated" if args[:2] == ("api", "-H") else gh(*args)

    monkeypatch.setattr(release, "gh", bad_read)
    with pytest.raises(ValueError, match="differs"):
        release.publish(TAG, REV)
    assert item["draft"] and len(uploads) == 3
    monkeypatch.setattr(release, "gh", gh)
    release.publish(TAG, REV)
    assert not item["draft"] and len(uploads) == 3
    with pytest.raises(ValueError, match="published"):
        release.publish(TAG, REV)


def test_repair_only_missing_files(draft):
    item, uploads, remote = draft
    partial_upload()
    release.publish(TAG, REV)
    assert not item["draft"] and len(uploads) == len(set(uploads)) == 3


@pytest.mark.parametrize("error", ["mirror", "target", "unexpected", "mismatch", "checksum"])
def test_never_overwrite_or_publish_on_mismatch(draft, monkeypatch, error):
    item, uploads, remote = draft
    partial_upload()
    if error == "mirror":
        monkeypatch.setenv("GITHUB_REPOSITORY", "mirror/fuwu")
    elif error == "target":
        item["target_commitish"] = "b" * 40
    elif error == "unexpected":
        item["assets"].append({"name": "other"})
    elif error == "mismatch":
        remote["SHA256SUMS"] = b"bad"
    else:
        Path("dist/SHA256SUMS").write_text("")
    with pytest.raises(ValueError):
        release.publish(TAG, REV)
    assert item["draft"] and uploads == ["SHA256SUMS"]


@pytest.mark.parametrize(("newer_draft", "prerelease", "policy"), [
    (False, False, "false"),
    (True, False, "legacy"),
    (False, True, "legacy"),
])
def test_late_retry_does_not_promote_old_release(draft, monkeypatch, newer_draft, prerelease, policy):
    item, uploads, remote = draft
    release.gh("release", "create", TAG, "--draft", "--verify-tag")
    gh = release.gh
    requests = []

    def with_newer_release(*args):
        if args[:2] == ("api", "--paginate"):
            pages = json.loads(gh(*args))
            pages[0].append(dict(tag_name="v1.2.10", draft=newer_draft, prerelease=prerelease))
            return json.dumps(pages)
        if args[:3] == ("api", "--method", "PATCH"):
            requests.append(args[-1])
        return gh(*args)

    monkeypatch.setattr(release, "gh", with_newer_release)
    release.publish(TAG, REV)
    assert not item["draft"] and requests == [f"make_latest={policy}"]


@pytest.mark.parametrize("replacement", ["", "b" * 40, "d" * 40],
                         ids=["deleted", "moved", "lightweight-to-annotated-same-commit"])
def test_remote_tag_changed_on_retry(draft, monkeypatch, replacement):
    item, uploads, remote = draft
    partial_upload()
    ref = f"refs/tags/{TAG}"
    valid = f"{REV}\t{ref}\n"
    # Deleted ref, moved ref, or a new annotated tag object for the same commit.
    changed = f"{replacement}\t{ref}\n" if replacement else ""
    if replacement.startswith("d"):
        changed += f"{REV}\t{ref}^{{}}\n"
    responses = iter([valid, valid, valid, changed])
    monkeypatch.setattr(release.subprocess, "check_output", lambda *a, **kw: next(responses))
    with pytest.raises(ValueError, match="Remote tag"):
        release.publish(TAG, REV)
    assert item["draft"]


@pytest.mark.parametrize("change", ["remove", "replace", "add", "publish", "edit"])
def test_draft_changed_during_last_download(draft, monkeypatch, change):
    item, uploads, remote = draft
    gh = release.gh
    downloads = []

    def change_during_read(*args):
        if args[:3] == ("api", "--method", "PATCH"):
            pytest.fail("Must not update a draft changed by another publisher")
        data = gh(*args)
        if args[:2] == ("api", "-H"):
            downloads.append(args[-1])
            if len(downloads) == 3:
                if change == "remove":
                    item["assets"].pop(0)
                elif change == "replace":
                    item["assets"][0]["id"] = "another-id"
                elif change == "publish":
                    item["draft"] = False
                elif change == "edit":
                    item["body"] = "Modified during verification"
                else:
                    item["assets"].append(dict(item["assets"][0], name="extra"))
        return data

    monkeypatch.setattr(release, "gh", change_during_read)
    with pytest.raises(ValueError, match="changed during asset|published or mismatched"):
        release.publish(TAG, REV)
    assert item["draft"] == (change != "publish")


def test_same_tag_replacement_before_upload(draft, monkeypatch):
    item, uploads, remote = draft
    partial_upload()
    gh = release.gh

    def replace_during_read(*args):
        if args[:2] == ("api", "--method"):
            pytest.fail("No uploads or publication after replacement")
        data = gh(*args)
        if args[:2] == ("api", "-H"):
            item["id"] = 99
        return data

    monkeypatch.setattr(release, "gh", replace_during_read)
    with pytest.raises(ValueError, match="changed before upload"):
        release.publish(TAG, REV)
    assert item["draft"] and uploads == ["SHA256SUMS"]
