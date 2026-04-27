"""Shared helpers for reading and writing page content streams."""

from __future__ import annotations

import pikepdf


def flatten_page_contents(page: pikepdf.Page) -> bytes:
    """Flatten a page /Contents object (stream or array) into bytes."""
    contents = page.obj.get("/Contents", None)
    if contents is None:
        return b""
    if isinstance(contents, pikepdf.Array):
        chunks: list[bytes] = []
        for part in contents:
            chunks.append(part.read_bytes())
        return b"\n".join(chunks)
    return contents.read_bytes()


def set_page_contents(pdf: pikepdf.Pdf, page: pikepdf.Page, data: bytes) -> None:
    """Replace page /Contents with a single stream."""
    page.obj[pikepdf.Name("/Contents")] = pikepdf.Stream(pdf, data)
