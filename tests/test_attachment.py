"""扫描件上传用例：类型、大小、魔数三类边界。"""

from __future__ import annotations

from tests.conftest import make_project

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 32
JPG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + b"\x00" * 32


def _post(client, hdr, pid, data, filename, content_type, **extra):
    form = {
        "guest_display_name": extra.get("guest", "嘉宾甲"),
        "consent_doc_no": extra.get("doc_no", "AUTH-2026-0500"),
        "scopes": extra.get("scopes", ["voice", "portrait", "episode", "clips"]),
        "valid_from": extra.get("valid_from", "2026-01-01"),
        "valid_until": extra.get("valid_until", "2030-12-31"),
        "recorded_by": "qa-operator",
    }
    return client.post(
        f"/api/ip/projects/{pid}/consents/attachment",
        data=form,
        files={"file": (filename, data, content_type)},
        headers=hdr,
    )


def test_pdf_attachment_accepted_and_key_stored(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    response = _post(client, hdr, project["id"], PDF_BYTES, "consent.pdf", "application/pdf")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["attachment_key"].startswith("consents/")
    assert body["attachment_key"].endswith(".pdf")
    assert body["attachment_content_type"] == "application/pdf"
    assert body["attachment_filename"] == "consent.pdf"
    assert body["attachment_size"] == len(PDF_BYTES)


def test_png_and_jpg_attachments_accepted(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    png = _post(client, hdr, project["id"], PNG_BYTES, "scan.png", "image/png", guest="嘉宾甲")
    jpg = _post(client, hdr, project["id"], JPG_BYTES, "scan.jpg", "image/jpeg", guest="嘉宾乙")
    assert png.status_code == 201, png.text
    assert jpg.status_code == 201, jpg.text
    assert png.json()["attachment_key"].endswith(".png")
    assert jpg.json()["attachment_key"].endswith(".jpg")


def test_docx_attachment_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    docx_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    response = _post(client, hdr, project["id"], b"PK\x03\x04fake-docx", "consent.docx", docx_mime)
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "UNSUPPORTED_ATTACHMENT_TYPE"


def test_oversized_attachment_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    oversized = b"%PDF-1.7\n" + b"0" * (10 * 1024 * 1024 + 16)
    response = _post(client, hdr, project["id"], oversized, "big.pdf", "application/pdf")
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "ATTACHMENT_TOO_LARGE"


def test_signature_mismatch_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    response = _post(client, hdr, project["id"], b"not-a-real-pdf", "consent.pdf", "application/pdf")
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "ATTACHMENT_SIGNATURE_MISMATCH"


def test_attachment_registration_updates_consent_status(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    assert project["consent_status"] == "missing"
    response = _post(client, hdr, project["id"], PDF_BYTES, "consent.pdf", "application/pdf")
    assert response.status_code == 201
    after = client.get(f"/api/ip/projects/{project['id']}", headers=hdr).json()
    assert after["consent_status"] == "complete"

def test_empty_attachment_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    response = _post(client, hdr, project["id"], b"", "empty.pdf", "application/pdf")
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "UNSUPPORTED_ATTACHMENT_TYPE"


def test_mime_only_filename_is_accepted(client, hdr):
    """文件名为空或没有扩展名时，退化为按 Content-Type 判定后缀。"""
    project = make_project(client, hdr, show_type="interview")
    response = _post(client, hdr, project["id"], PDF_BYTES, "scan", "application/pdf")
    assert response.status_code == 201, response.text
    assert response.json()["attachment_key"].endswith(".pdf")


def test_invalid_date_in_multipart_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    response = _post(
        client, hdr, project["id"], PDF_BYTES, "scan.pdf", "application/pdf", valid_until="2030-13-45"
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INVALID_CONSENT_FORM"


def test_health_endpoint(client):
    response = client.get("/api/ip/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
