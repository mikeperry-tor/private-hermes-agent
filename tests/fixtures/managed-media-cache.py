"""Offline verification of 0014-managed-media-cache inside the derived Hermes image."""
import asyncio
import base64
import os
from pathlib import Path
from tempfile import TemporaryDirectory

PNG = base64.b64decode(
    b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 16


def main():
    import agent.ssh_context_references as ssh_refs
    import hermes_cli.main_resume_args as resume_args
    from tools import image_source as isrc
    from tools.delegate_tool_workspace import managed_child_images

    orig_managed = resume_args.uses_managed_executor
    orig_workspace = ssh_refs.reference_workspace
    orig_home = os.environ.get("HERMES_HOME")
    try:
        with TemporaryDirectory(prefix="managed-media-cache-") as tmp:
            root = Path(tmp)
            home = root / "hermes"
            other_home = root / "other_hermes"
            os.environ["HERMES_HOME"] = str(home)
            resume_args.uses_managed_executor = lambda: True
            ssh_refs.reference_workspace = lambda _cwd=None: None

            for subdir in (
                "cache/images",
                "cache/browser-use/screenshots",
                "cache/vision",
                "cache/generated",
                "images",
            ):
                target = home / subdir / "shot.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(PNG)
                resolved = asyncio.run(isrc.resolve_image_source(str(target), isrc.ResolveContext()))
                assert resolved.data == PNG and resolved.mime == "image/png" and resolved.origin == "file", resolved

            clip = home / "cache" / "videos" / "clip.mp4"
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.write_bytes(MP4)
            try:
                asyncio.run(isrc.resolve_image_source(str(clip), isrc.ResolveContext(), permitted=("image",)))
            except isrc.NotAnImage:
                pass
            else:
                raise AssertionError("video unexpectedly accepted under image-only permitted tuple")
            video = asyncio.run(isrc.resolve_image_source(str(clip), isrc.ResolveContext(), permitted=("video",)))
            assert video.mime == "video/mp4" and video.origin == "file", video

            for relpath in (
                "attachments/session-hash/upload.png",
                "cache/computer_use/elements.png",
                "cache/web/page.png",
                "cache/documents/doc.png",
                "cache/browser-use/lightpanda/shot.png",
                "profiles/other/cache/images/other.png",
            ):
                blocked = home / relpath
                blocked.parent.mkdir(parents=True, exist_ok=True)
                blocked.write_bytes(PNG)
                try:
                    asyncio.run(isrc.resolve_image_source(str(blocked), isrc.ResolveContext()))
                except isrc.SourceNotFound:
                    pass
                else:
                    raise AssertionError(f"blocked host path unexpectedly allowed: {relpath}")

            cache_dir = home / "cache" / "images"
            outside = root / "outside.png"
            outside.write_bytes(PNG)
            link_inside = cache_dir / "link_inside.png"
            link_inside.symlink_to(cache_dir / "shot.png")
            link_outside = cache_dir / "link_outside.png"
            link_outside.symlink_to(outside)
            for candidate in (str(link_inside), str(link_outside), str(cache_dir / ".." / ".." / "outside.png")):
                try:
                    asyncio.run(isrc.resolve_image_source(candidate, isrc.ResolveContext()))
                except isrc.SourceNotFound:
                    pass
                else:
                    raise AssertionError(f"symlink or traversal unexpectedly allowed: {candidate}")

            secret_in_cache = cache_dir / ".env"
            secret_in_cache.write_bytes(PNG)
            try:
                asyncio.run(isrc.resolve_image_source(str(secret_in_cache), isrc.ResolveContext()))
            except isrc.SourceUnsafe:
                pass
            else:
                raise AssertionError(".env inside cache/images was not blocked")

            try:
                asyncio.run(isrc.resolve_image_source("~/.hermes/cache/images/shot.png", isrc.ResolveContext()))
            except isrc.SourceUnsafe:
                pass
            else:
                raise AssertionError("tilde path was not rejected")

            other_shot = other_home / "cache" / "images" / "other.png"
            other_shot.parent.mkdir(parents=True, exist_ok=True)
            other_shot.write_bytes(PNG)
            child = managed_child_images(
                "inspect", [str(cache_dir / "shot.png"), str(other_shot)], [], [], native=True, session_id="s1",
            )
            assert isinstance(child, list) and len(child) == 2, child
            assert str((cache_dir / "shot.png").resolve()) in child[0]["text"], child
            assert str(other_shot) not in child[0]["text"], child
    finally:
        resume_args.uses_managed_executor = orig_managed
        ssh_refs.reference_workspace = orig_workspace
        if orig_home is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = orig_home
    print("PASS: 0014-managed-media-cache qualification")


if __name__ == "__main__":
    main()
