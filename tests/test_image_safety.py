"""Image parser boundaries and equivalent, isolated font caches."""
from concurrent.futures import ThreadPoolExecutor
import struct
import threading
import zlib

import pytest
from PIL import Image, ImageFont

from plotproof.core import generate_group
import plotproof.render as renderer
import plotproof.validation as validator


@pytest.mark.parametrize("invalid", ["disguised_jpeg", "oversized_header", "grayscale"])
def test_invalid_image_headers_are_rejected_before_pixel_decode(tmp_path, monkeypatch, invalid):
    task = generate_group(23, "grouped_bar", "lookup")[0]
    path = tmp_path / "untrusted.png"
    if invalid == "disguised_jpeg":
        Image.new("RGB", (16, 16)).save(path, format="JPEG")
    elif invalid == "grayscale":
        Image.new("L", (1280, 800)).save(path, format="PNG")
    else:
        # A large declared canvas without allocating its pixels. Recompute the
        # IHDR CRC so PNG identification succeeds; decoding must never begin.
        Image.new("RGB", (1, 1)).save(path, format="PNG")
        data = bytearray(path.read_bytes())
        data[16:24] = struct.pack(">II", 8000, 8000)
        data[29:33] = struct.pack(">I", zlib.crc32(data[12:29]))
        path.write_bytes(data)

    decode_calls = []

    def unexpected_decode(*args, **kwargs):
        decode_calls.append(True)
        raise AssertionError("Invalid image reached pixel decoding/allocation")

    monkeypatch.setattr(Image.Image, "convert", unexpected_decode)
    monkeypatch.setattr(Image.Image, "load", unexpected_decode)
    monkeypatch.setattr(validator.np, "array", unexpected_decode)
    result = validator.validate_task(task, path, {})
    assert result["accepted"] is False
    assert not decode_calls
    assert any(check["name"] == "image_read" and not check["passed"] for check in result["checks"])
    if invalid != "disguised_jpeg":
        assert not next(check for check in result["checks"] if check["name"] == "image_format")["passed"]


@pytest.mark.parametrize("family", ["grouped_bar", "stacked_bar", "line"])
@pytest.mark.parametrize("variant", [0, 1, 2])
def test_font_caches_preserve_png_manifest_and_complete_audit(tmp_path, monkeypatch, family, variant):
    task = generate_group(23, family, "lookup")[variant]
    uncached_path = tmp_path / "uncached.png"
    with monkeypatch.context() as context:
        context.setattr(renderer, "_font", lambda size: ImageFont.load_default(size=size))
        context.setattr(validator, "_font", lambda size: ImageFont.load_default(size=size))
        expected_manifest = renderer.render_task(task, uncached_path)
        expected_audit = validator.validate_task(task, uncached_path, expected_manifest)
    cached_path = tmp_path / "cached.png"
    manifest = renderer.render_task(task, cached_path)
    audit = validator.validate_task(task, cached_path, manifest)
    assert expected_audit["accepted"] is True
    assert cached_path.read_bytes() == uncached_path.read_bytes()
    assert manifest == expected_manifest
    assert audit == expected_audit


@pytest.mark.parametrize("module", [renderer, validator])
def test_font_caches_are_bounded_and_owned_by_each_thread(module, monkeypatch):
    monkeypatch.setattr(module, "_font_state", threading.local())
    for size in range(8, 48):
        module._font(size)
    assert module._font_state.load.cache_info().currsize == 32
    barrier = threading.Barrier(2)

    def load_font():
        first = module._font(17)
        barrier.wait(timeout=10)
        assert module._font(17) is first
        return first

    with ThreadPoolExecutor(max_workers=2) as executor:
        fonts = list(executor.map(lambda _: load_font(), range(2)))
    assert fonts[0] is not fonts[1]


def test_renderer_and_validator_keep_separate_font_objects():
    assert renderer._font(17) is not validator._font(17)
