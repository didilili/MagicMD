import struct
import zlib

import httpx
import pytest

from magicmd.assets import (
    download_images,
    download_videos,
    infer_image_extension,
    rewrite_markdown_image_links,
)
from magicmd.models import Article, ExtractionInfo, ImageAsset, VideoAsset


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def _gray_alpha_png(width: int, height: int, gray: int, alpha: int) -> bytes:
    raw = b"".join(b"\x00" + bytes([gray, alpha]) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk("IHDR".encode(), struct.pack(">IIBBBBB", width, height, 8, 4, 0, 0, 0))
        + _png_chunk("IDAT".encode(), zlib.compress(raw))
        + _png_chunk("IEND".encode(), b"")
    )


def test_infer_image_extension_from_wechat_url():
    assert infer_image_extension("https://example.com/img?wx_fmt=jpeg") == "jpg"


def test_infer_image_extension_ignores_wechat_other_when_content_type_known():
    assert infer_image_extension("https://example.com/img?wx_fmt=other", "image/jpeg") == "jpg"


def test_rewrite_markdown_image_links_handles_parentheses():
    markdown = "![alt](https://example.com/a_(1).png)"
    images = [
        ImageAsset(
            source_url="https://example.com/a_(1).png",
            local_path="images/img_001.png",
            alt="alt",
        )
    ]

    assert rewrite_markdown_image_links(markdown, images) == "![alt](images/img_001.png)"


@pytest.mark.parametrize("title", ['"结构图"', "'结构图'", "(结构图)"])
def test_rewrite_markdown_image_links_preserves_optional_title(title):
    markdown = f"![结构图](https://example.com/a_(1).png {title})"
    images = [
        ImageAsset(
            source_url="https://example.com/a_(1).png",
            local_path="images/a.png",
            alt="结构图",
        )
    ]

    assert rewrite_markdown_image_links(markdown, images) == f"![结构图](images/a.png {title})"


def test_rewrite_markdown_image_links_keeps_images_block_separated():
    markdown = "正文![alt](https://example.com/a.png)后文"
    images = [
        ImageAsset(
            source_url="https://example.com/a.png",
            local_path="images/img_001.png",
            alt="alt",
        )
    ]

    assert (
        rewrite_markdown_image_links(markdown, images)
        == "正文\n\n![alt](images/img_001.png)\n\n后文"
    )


def test_rewrite_markdown_image_links_keeps_linked_images_intact():
    markdown = "[![Image](https://example.com/a.png)](https://mp.weixin.qq.com/mp/appmsgalbum?id=1)"
    images = [
        ImageAsset(
            source_url="https://example.com/a.png",
            local_path="images/img_001.png",
            alt="Image",
        )
    ]

    assert (
        rewrite_markdown_image_links(markdown, images)
        == "[![Image](images/img_001.png)](https://mp.weixin.qq.com/mp/appmsgalbum?id=1)"
    )


def test_download_images_honors_filename_pattern(monkeypatch, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"image")

    article = Article(
        title="图片命名文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown="![Image](https://example.com/a.jpg)",
        images=[ImageAsset(source_url="https://example.com/a.jpg")],
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )
    monkeypatch.setattr("magicmd.assets._image_transport", lambda: httpx.MockTransport(handler))

    next_article = download_images(
        article,
        tmp_path,
        image_dir_name="images",
        filename_pattern="asset-{index}.{ext}",
    )

    assert (tmp_path / "images" / "asset-1.jpg").exists()
    assert next_article.images[0].local_path == "images/asset-1.jpg"
    assert "![Image](images/asset-1.jpg)" in next_article.content_markdown


def test_download_images_honors_markdown_path_template(monkeypatch, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"image")

    article = Article(
        title="图片路径文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown="![Image](https://example.com/a.png)",
        images=[ImageAsset(source_url="https://example.com/a.png")],
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )
    monkeypatch.setattr("magicmd.assets._image_transport", lambda: httpx.MockTransport(handler))

    next_article = download_images(
        article,
        tmp_path,
        image_dir_name="assets/images",
        filename_pattern="cover_{index:02d}.{ext}",
        markdown_path_pattern="/static/{directory}/{filename}",
    )

    assert (tmp_path / "assets" / "images" / "cover_01.png").exists()
    assert next_article.images[0].local_path == "/static/assets/images/cover_01.png"
    assert "![Image](/static/assets/images/cover_01.png)" in next_article.content_markdown


def test_download_images_saves_cover_images_without_rewriting_markdown(monkeypatch, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"image")

    article = Article(
        title="封面文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown="正文\n\n![Image](https://example.com/body.jpg)",
        cover_image=ImageAsset(source_url="https://example.com/cover.jpg", alt="cover"),
        share_cover_image=ImageAsset(source_url="https://example.com/share.jpg", alt="share cover"),
        images=[ImageAsset(source_url="https://example.com/body.jpg")],
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )
    monkeypatch.setattr("magicmd.assets._image_transport", lambda: httpx.MockTransport(handler))

    next_article = download_images(article, tmp_path)

    assert (tmp_path / "images" / "img_001.jpg").exists()
    assert (tmp_path / "images" / "cover.jpg").exists()
    assert (tmp_path / "images" / "share_cover.jpg").exists()
    assert next_article.images[0].local_path == "images/img_001.jpg"
    assert next_article.cover_image is not None
    assert next_article.cover_image.local_path == "images/cover.jpg"
    assert next_article.share_cover_image is not None
    assert next_article.share_cover_image.local_path == "images/share_cover.jpg"
    assert "![Image](images/img_001.jpg)" in next_article.content_markdown
    assert "cover.jpg" not in next_article.content_markdown
    assert "share_cover.jpg" not in next_article.content_markdown


def test_download_images_saves_cover_images_without_touching_markdown_when_body_has_no_images(
    monkeypatch, tmp_path
):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"image")

    article = Article(
        title="纯封面文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown="正文\n\n",
        cover_image=ImageAsset(source_url="https://example.com/cover.jpg", alt="cover"),
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )
    monkeypatch.setattr("magicmd.assets._image_transport", lambda: httpx.MockTransport(handler))

    next_article = download_images(article, tmp_path)

    assert (tmp_path / "images" / "cover.jpg").exists()
    assert next_article.cover_image is not None
    assert next_article.cover_image.local_path == "images/cover.jpg"
    assert next_article.content_markdown == "正文\n\n"


def test_download_images_keeps_pngs_invisible_on_white_background(monkeypatch, tmp_path):
    invisible_png = _gray_alpha_png(4, 4, gray=255, alpha=255)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://example.com/decor.png":
            return httpx.Response(200, headers={"content-type": "image/png"}, content=invisible_png)
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"jpg")

    article = Article(
        title="海报模板文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown=(
            "![Image](https://example.com/decor.png)\n\n![Image](https://example.com/content.jpg)"
        ),
        images=[
            ImageAsset(source_url="https://example.com/decor.png"),
            ImageAsset(source_url="https://example.com/content.jpg"),
        ],
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )
    monkeypatch.setattr("magicmd.assets._image_transport", lambda: httpx.MockTransport(handler))

    next_article = download_images(article, tmp_path)

    assert "![Image](images/img_001.png)" in next_article.content_markdown
    assert "![Image](images/img_002.jpg)" in next_article.content_markdown
    assert [image.source_url for image in next_article.images] == [
        "https://example.com/decor.png",
        "https://example.com/content.jpg",
    ]
    assert (tmp_path / "images" / "img_001.png").exists()
    assert (tmp_path / "images" / "img_002.jpg").exists()


def test_download_videos_saves_local_file_and_rewrites_markdown(monkeypatch, tmp_path):
    article = Article(
        title="视频文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown="[视频](https://mpvideo.qpic.cn/demo.f10002.mp4?auth\\_key=abc)",
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["referer"] == article.source_url
        assert str(request.url) == "https://mpvideo.qpic.cn/demo.f10002.mp4?auth_key=abc"
        return httpx.Response(200, headers={"content-type": "video/mp4"}, content=b"\x00\x00\x00\x10ftypisom0000")

    monkeypatch.setattr("magicmd.assets._video_transport", lambda: httpx.MockTransport(handler))

    next_article = download_videos(article, tmp_path)

    assert next_article.content_markdown == "[视频](videos/video_001.mp4)"
    assert (tmp_path / "videos" / "video_001.mp4").read_bytes() == b"\x00\x00\x00\x10ftypisom0000"
    assert next_article.videos == [
        VideoAsset(
            source_url="https://mpvideo.qpic.cn/demo.f10002.mp4?auth_key=abc",
            local_path="videos/video_001.mp4",
            extension=".mp4",
        )
    ]
    assert next_article.to_metadata()["videos"] == [
        {
            "source_url": "https://mpvideo.qpic.cn/demo.f10002.mp4?auth_key=abc",
            "local_path": "videos/video_001.mp4",
            "extension": ".mp4",
        }
    ]


def test_download_videos_reuses_one_asset_for_duplicate_source(monkeypatch, tmp_path):
    video_url = "https://mpvideo.qpic.cn/demo.mp4"
    article = Article(
        title="重复视频文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown=f"[视频]({video_url})\n\n[视频]({video_url})",
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, headers={"content-type": "video/mp4"}, content=b"\x00\x00\x00\x10ftypisom0000")

    monkeypatch.setattr("magicmd.assets._video_transport", lambda: httpx.MockTransport(handler))

    next_article = download_videos(article, tmp_path)

    assert len(requests) == 1
    assert next_article.content_markdown == (
        "[视频](videos/video_001.mp4)\n\n[视频](videos/video_001.mp4)"
    )
    assert next_article.videos == [
        VideoAsset(
            source_url=video_url,
            local_path="videos/video_001.mp4",
            extension=".mp4",
        )
    ]


def test_download_videos_retry_preserves_existing_asset_and_uses_next_path(monkeypatch, tmp_path):
    first_url = "https://mpvideo.qpic.cn/first.mp4"
    second_url = "https://mpvideo.qpic.cn/second.mp4"
    existing_path = tmp_path / "videos" / "video_001.mp4"
    existing_path.parent.mkdir()
    existing_path.write_bytes(b"first-video")
    article = Article(
        title="视频重试文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown=f"[视频]({first_url})\n\n[视频]({second_url})",
        videos=[
            VideoAsset(
                source_url=first_url,
                local_path="videos/video_001.mp4",
                extension=".mp4",
            )
        ],
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )
    requested_urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(200, headers={"content-type": "video/mp4"}, content=b"\x00\x00\x00\x10ftypisom0001")

    monkeypatch.setattr("magicmd.assets._video_transport", lambda: httpx.MockTransport(handler))

    next_article = download_videos(article, tmp_path)

    assert requested_urls == [second_url]
    assert existing_path.read_bytes() == b"first-video"
    assert (tmp_path / "videos" / "video_002.mp4").read_bytes() == b"\x00\x00\x00\x10ftypisom0001"
    assert next_article.content_markdown == (
        "[视频](videos/video_001.mp4)\n\n[视频](videos/video_002.mp4)"
    )
    assert next_article.videos == [
        VideoAsset(
            source_url=first_url,
            local_path="videos/video_001.mp4",
            extension=".mp4",
        ),
        VideoAsset(
            source_url=second_url,
            local_path="videos/video_002.mp4",
            extension=".mp4",
        ),
    ]


@pytest.mark.parametrize("constant_template", ["filename", "markdown_path"])
def test_download_videos_stops_when_collision_template_cannot_advance(
    constant_template, monkeypatch, tmp_path
):
    first_url = "https://mpvideo.qpic.cn/first.mp4"
    second_url = "https://mpvideo.qpic.cn/second.mp4"
    format_calls = []

    class GuardedPattern(str):
        def format(self, *args, **kwargs):
            format_calls.append((args, kwargs))
            if len(format_calls) > 2:
                raise RuntimeError("allocation_loop_guard_triggered")
            return super().format(*args, **kwargs)

    if constant_template == "filename":
        filename_pattern = GuardedPattern("video.{ext}")
        markdown_path_pattern = "{directory}/{filename}"
        existing_path = tmp_path / "videos" / "video.mp4"
    else:
        filename_pattern = "video_{index:03d}.{ext}"
        markdown_path_pattern = GuardedPattern("videos/video.mp4")
        existing_path = tmp_path / "videos" / "video_001.mp4"

    existing_path.parent.mkdir()
    existing_path.write_bytes(b"first-video")
    article = Article(
        title="固定视频路径文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown=f"[视频](videos/video.mp4)\n\n[视频]({second_url})",
        videos=[
            VideoAsset(
                source_url=first_url,
                local_path="videos/video.mp4",
                extension=".mp4",
            )
        ],
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "video/mp4"}, content=b"\x00\x00\x00\x10ftypisom0001")

    monkeypatch.setattr("magicmd.assets._video_transport", lambda: httpx.MockTransport(handler))

    next_article = download_videos(
        article,
        tmp_path,
        filename_pattern=filename_pattern,
        markdown_path_pattern=markdown_path_pattern,
    )

    assert len(format_calls) == 2
    assert existing_path.read_bytes() == b"first-video"
    assert next_article.content_markdown == (f"[视频](videos/video.mp4)\n\n[视频]({second_url})")
    assert next_article.videos == article.videos
    assert next_article.extraction.warnings == [
        (
            f"video_download_failed:{second_url}:"
            "video_path_allocation_failed:repeated_candidate:videos/video.mp4"
        )
    ]


def test_download_videos_honors_media_path_templates(monkeypatch, tmp_path):
    article = Article(
        title="视频路径文章",
        platform="wechat",
        source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown="[视频](https://mpvideo.qpic.cn/demo.mp4)",
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "video/mp4"}, content=b"\x00\x00\x00\x10ftypisom0000")

    monkeypatch.setattr("magicmd.assets._video_transport", lambda: httpx.MockTransport(handler))

    next_article = download_videos(
        article,
        tmp_path,
        video_dir_name="assets/videos",
        filename_pattern="clip_{index:02d}.{ext}",
        markdown_path_pattern="/static/{directory}/{filename}",
    )

    assert next_article.content_markdown == "[视频](/static/assets/videos/clip_01.mp4)"
    assert (tmp_path / "assets" / "videos" / "clip_01.mp4").read_bytes() == b"\x00\x00\x00\x10ftypisom0000"


@pytest.mark.parametrize("mime", ["text/html", "video/mp4"])
def test_download_videos_rejects_player_html_even_with_video_header(monkeypatch, tmp_path, mime):
    article = Article(
        title="Demo", platform="wechat", source_url="https://mp.weixin.qq.com/s/demo",
        content_markdown="[视频](https://example.org/player)",
        extraction=ExtractionInfo(platform="wechat", parser="wechat"),
    )

    def handler(request):
        return httpx.Response(200, headers={"content-type": mime}, content=b"<html>player</html>")

    monkeypatch.setattr("magicmd.assets._video_transport", lambda: httpx.MockTransport(handler))
    result = download_videos(article, tmp_path)
    assert not result.videos
    assert not list((tmp_path / "videos").iterdir())
    assert result.content_markdown == article.content_markdown
    assert "invalid_video_content" in result.extraction.warnings[0]
