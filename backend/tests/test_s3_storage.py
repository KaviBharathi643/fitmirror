"""Live LocalStack S3 integration tests for ObjectStoragePort and S3StorageAdapter."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest

from app.adapters.s3_storage import S3StorageAdapter
from app.core.config import Settings
from app.ports.object_storage import (
    ObjectStorageError,
    garment_asset_key,
    profile_original_key,
    saved_outfit_key,
    staging_upload_key,
    unsaved_preview_key,
)


@pytest.fixture
async def s3_storage() -> AsyncIterator[S3StorageAdapter]:
    """Provide S3StorageAdapter backed by live LocalStack with isolated bucket."""
    bucket = f"fitmirror-test-{uuid4().hex[:10]}"
    settings = Settings(s3_bucket_name=bucket)
    adapter = S3StorageAdapter(settings)
    await adapter.ensure_bucket_exists()
    yield adapter


@pytest.mark.asyncio
async def test_presigned_put_get_head_copy_and_batch_delete_live_localstack(
    s3_storage: S3StorageAdapter,
) -> None:
    alice_id = uuid4()
    upload_id = uuid4()
    job_id = uuid4()
    outfit_id = uuid4()
    asset_id = uuid4()

    staging_key = staging_upload_key(alice_id, upload_id)
    payload = b"\x89PNG\r\n\x1a\nfitmirror-s3-integration-payload"
    sha256_b64 = base64.b64encode(hashlib.sha256(payload).digest()).decode("ascii")

    # 1. Presigned PUT bound to Content-Type, Content-Length, and SHA-256 checksum
    put_presign = await s3_storage.create_presigned_put(
        staging_key,
        owner_user_id=alice_id,
        content_type="image/png",
        content_length=len(payload),
        sha256_base64=sha256_b64,
        expires_seconds=300,
    )
    assert put_presign.method == "PUT"
    assert put_presign.required_headers["Content-Type"] == "image/png"
    assert put_presign.required_headers["Content-Length"] == str(len(payload))
    assert put_presign.required_headers["x-amz-checksum-sha256"] == sha256_b64
    put_qs = parse_qs(urlparse(put_presign.url).query)
    signed_hdrs = put_qs["X-Amz-SignedHeaders"][0].split(";")
    assert "content-length" in signed_hdrs
    assert "content-type" in signed_hdrs
    assert "x-amz-checksum-sha256" in signed_hdrs
    assert put_qs["X-Amz-Expires"] == ["300"]

    async with httpx.AsyncClient() as http_client:
        put_resp = await http_client.put(
            put_presign.url,
            content=payload,
            headers=put_presign.required_headers,
        )
        assert put_resp.status_code in (200, 201), put_resp.text

    # 2. HeadObject verifies exact uploaded byte length & type
    head = await s3_storage.head_object(staging_key, owner_user_id=alice_id)
    assert head.content_length == len(payload)
    assert head.content_type == "image/png"

    # 3. Verify private PublicAccessBlock configuration is enforced on the bucket
    async with s3_storage._client() as s3_client:
        pab = await s3_client.get_public_access_block(Bucket=s3_storage._bucket)
        cfg = pab["PublicAccessBlockConfiguration"]
        assert cfg["BlockPublicAcls"] is True
        assert cfg["IgnorePublicAcls"] is True
        assert cfg["BlockPublicPolicy"] is True
        assert cfg["RestrictPublicBuckets"] is True

    # 4. Presigned GET serves exact bytes with private no-store cache header
    get_presign = await s3_storage.create_presigned_get(
        staging_key,
        owner_user_id=alice_id,
        expires_seconds=300,
    )
    async with httpx.AsyncClient() as http_client:
        get_resp = await http_client.get(get_presign.url)
        assert get_resp.status_code == 200
        assert get_resp.content == payload
        assert "no-store" in get_resp.headers.get("Cache-Control", "")

    # 5. Short-TTL presigned URL carries exact X-Amz-Expires & expires_at
    expiring_get = await s3_storage.create_presigned_get(
        staging_key,
        owner_user_id=alice_id,
        expires_seconds=60,
    )
    parsed_qs = parse_qs(urlparse(expiring_get.url).query)
    assert parsed_qs["X-Amz-Expires"] == ["60"]
    assert "X-Amz-Signature" in parsed_qs
    assert parsed_qs["response-cache-control"] == ["private, no-store, max-age=0"]

    # 6. CopyObject promotion from previews/unsaved/ -> saved/
    unsaved_key = unsaved_preview_key(alice_id, job_id)
    saved_key = saved_outfit_key(alice_id, outfit_id, asset_id)
    await s3_storage.put_object_bytes(
        unsaved_key,
        b"webp-preview-bytes",
        content_type="image/webp",
        owner_user_id=alice_id,
    )
    copied_meta = await s3_storage.copy_object(
        unsaved_key,
        saved_key,
        owner_user_id=alice_id,
    )
    assert copied_meta.content_length == len(b"webp-preview-bytes")
    assert await s3_storage.get_object_bytes(saved_key, owner_user_id=alice_id) == (
        b"webp-preview-bytes"
    )

    # 7. Batch DeleteObjects removes all targeted keys and reports zero failures
    garm_key = garment_asset_key(alice_id, uuid4(), "clean.webp")
    prof_key = profile_original_key(alice_id, uuid4())
    await s3_storage.put_object_bytes(
        garm_key, b"garment", content_type="image/webp", owner_user_id=alice_id
    )
    await s3_storage.put_object_bytes(
        prof_key, b"profile", content_type="image/webp", owner_user_id=alice_id
    )

    del_result = await s3_storage.delete_objects(
        [staging_key, unsaved_key, saved_key, garm_key, prof_key]
    )
    assert del_result.all_succeeded is True
    assert set(del_result.deleted_keys) == {
        staging_key,
        unsaved_key,
        saved_key,
        garm_key,
        prof_key,
    }
    for deleted in (staging_key, unsaved_key, saved_key, garm_key, prof_key):
        with pytest.raises(ObjectStorageError) as exc_info:
            await s3_storage.head_object(deleted, owner_user_id=alice_id)
        assert exc_info.value.code == "OBJECT_NOT_FOUND"


@pytest.mark.asyncio
async def test_storage_ownership_traversal_and_ttl_bounds(
    s3_storage: S3StorageAdapter,
) -> None:
    alice_id = uuid4()
    bob_id = uuid4()
    bob_key = staging_upload_key(bob_id, uuid4())
    await s3_storage.put_object_bytes(
        bob_key, b"bob-secret", content_type="image/webp", owner_user_id=bob_id
    )

    # Cross-tenant access attempts denied before touching storage
    for action in (
        s3_storage.create_presigned_put(
            bob_key, owner_user_id=alice_id, content_type="image/webp", content_length=10
        ),
        s3_storage.create_presigned_get(bob_key, owner_user_id=alice_id),
        s3_storage.head_object(bob_key, owner_user_id=alice_id),
        s3_storage.get_object_bytes(bob_key, owner_user_id=alice_id),
        s3_storage.copy_object(
            bob_key,
            saved_outfit_key(alice_id, uuid4(), uuid4()),
            owner_user_id=alice_id,
        ),
    ):
        with pytest.raises(ObjectStorageError) as exc_info:
            await action
        assert exc_info.value.code == "OWNERSHIP_VIOLATION"

    # Path traversal and bad TTL bounds rejected
    with pytest.raises(ObjectStorageError) as trav_exc:
        await s3_storage.head_object(f"profiles/{alice_id}/../{bob_id}/orig.webp")
    assert trav_exc.value.code == "INVALID_OBJECT_KEY"

    with pytest.raises(ObjectStorageError) as ttl_exc:
        await s3_storage.create_presigned_get(
            staging_upload_key(alice_id, uuid4()),
            owner_user_id=alice_id,
            expires_seconds=901,
        )
    assert ttl_exc.value.code == "INVALID_PRESIGN_TTL"
