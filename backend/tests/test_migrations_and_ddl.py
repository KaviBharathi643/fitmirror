"""Real PostgreSQL 16 integration tests for schema, constraints, triggers, and seeds.

Runs against the live fitmirror-postgres-16 instance using rolled-back SAVEPOINT
transactions so the migrated schema and seeded catalog remain spotless across runs.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import build_async_engine
from app.models import (
    DeletionRequest,
    Garment,
    GarmentAsset,
    GenerationCache,
    Outfit,
    OutfitItem,
    PersonProfile,
    PersonRepresentation,
    TryOnJob,
    TryOnResult,
    User,
    UserIdentity,
    WardrobeItem,
)
from app.seeds.catalog_seed import (
    V1_ELIGIBLE_SUBCATEGORIES,
    deterministic_seed_uuid,
    seed_catalog,
)

EXPECTED_18_TABLES = {
    "users",
    "user_identities",
    "refresh_tokens",
    "revoked_access_tokens",
    "user_preferences",
    "person_profiles",
    "person_representations",
    "garments",
    "garment_assets",
    "wardrobe_items",
    "tryon_jobs",
    "tryon_results",
    "generation_cache",
    "outfits",
    "outfit_items",
    "consent_records",
    "deletion_requests",
    "audit_logs",
}


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Yield an isolated SAVEPOINT-backed AsyncSession connected to live PostgreSQL 16."""
    engine = build_async_engine(Settings())
    try:
        async with engine.connect() as conn:
            tx = await conn.begin()
            session = AsyncSession(
                bind=conn,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            try:
                yield session
            finally:
                await session.close()
                await tx.rollback()
    finally:
        await engine.dispose()


async def _create_user(session: AsyncSession, email: str) -> User:
    now = datetime.now(UTC)
    user = User(
        display_name=email.split("@", 1)[0],
        is_adult_confirmed=True,
        adult_confirmed_at=now,
    )
    session.add(user)
    await session.flush()
    session.add(
        UserIdentity(
            user_id=user.id,
            provider="password",
            identifier=email,
            password_hash="argon2id-test-placeholder",
        )
    )
    await session.flush()
    return user


async def _create_profile_and_repr(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    is_sample_model: bool = False,
    name: str = "Studio Profile",
    framing_type: str = "upper_body",
) -> tuple[PersonProfile, PersonRepresentation]:
    profile = PersonProfile(
        user_id=user_id,
        is_sample_model=is_sample_model,
        name=name,
        framing_type=framing_type,
        validation_status="ready",
    )
    session.add(profile)
    await session.flush()
    uid_part = str(user_id) if user_id is not None else "sample"
    repr_row = PersonRepresentation(
        person_profile_id=profile.id,
        repr_version=1,
        status="ready",
        canonical_s3_key=f"processed/{uid_part}/{profile.id}/canonical.webp",
        pose_keypoints_s3_key=f"processed/{uid_part}/{profile.id}/pose.json",
        silhouette_mask_s3_key=f"processed/{uid_part}/{profile.id}/mask.png",
        torso_bbox_json={"x": 100, "y": 120, "w": 300, "h": 420},
        is_active=True,
    )
    session.add(repr_row)
    await session.flush()
    return profile, repr_row


async def _create_garment(
    session: AsyncSession,
    *,
    owner_user_id: uuid.UUID,
    name: str = "User Test Tee",
) -> Garment:
    garment = Garment(
        owner_user_id=owner_user_id,
        is_system_catalog=False,
        name=name,
        category="upper_body",
        subcategory="T-Shirts",
        is_tryon_supported=True,
        extraction_status="ready",
    )
    session.add(garment)
    await session.flush()
    return garment


async def _create_job_and_result(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    profile: PersonProfile,
    repr_row: PersonRepresentation,
    garment: Garment,
) -> tuple[TryOnJob, TryOnResult]:
    job = TryOnJob(
        user_id=user_id,
        person_profile_id=profile.id,
        person_repr_id=repr_row.id,
        garment_id=garment.id,
        cache_key=uuid.uuid4().hex + uuid.uuid4().hex,
        provider="vertex_ai",
        model_version="virtual-try-on-001",
        status="succeeded",
        cache_hit=False,
    )
    session.add(job)
    await session.flush()
    result = TryOnResult(
        job_id=job.id,
        user_id=user_id,
        person_profile_id=profile.id,
        garment_id=garment.id,
        preview_s3_key=f"unsaved/{user_id}/{job.id}.webp",
        width_px=768,
        height_px=1024,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    session.add(result)
    await session.flush()
    return job, result


@pytest.mark.asyncio
async def test_all_18_tables_indexes_and_triggers_exist(db_session: AsyncSession) -> None:
    tables_res = await db_session.execute(
        text(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_type = 'BASE TABLE'
              AND table_name <> 'alembic_version'
            """
        )
    )
    table_names = {row[0] for row in tables_res.all()}
    assert len(table_names) == 18
    assert table_names == EXPECTED_18_TABLES

    triggers_res = await db_session.execute(
        text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
    )
    trigger_names = {row[0] for row in triggers_res.all()}
    assert trigger_names == {
        "trg_tryon_jobs_tenant_guard",
        "trg_outfits_tenant_guard",
        "trg_outfit_items_tenant_guard",
        "trg_wardrobe_tenant_guard",
    }

    indexes_res = await db_session.execute(
        text(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'public' AND tablename <> 'alembic_version'
            """
        )
    )
    index_names = {row[0] for row in indexes_res.all()}
    assert {
        "idx_users_active",
        "idx_refresh_family",
        "idx_revoked_jti_expiry",
        "idx_profiles_user_active",
        "uq_active_person_repr",
        "idx_garments_owner_active",
        "idx_jobs_user_status",
        "uq_jobs_idempotency",
        "idx_results_unsaved_expiry",
        "idx_deletions_pending",
    }.issubset(index_names)


@pytest.mark.asyncio
async def test_catalog_seed_counts_and_idempotency(db_session: AsyncSession) -> None:
    sample_count = await db_session.scalar(
        select(func.count())
        .select_from(PersonProfile)
        .where(PersonProfile.is_sample_model.is_(True))
    )
    garment_count = await db_session.scalar(
        select(func.count()).select_from(Garment).where(Garment.is_system_catalog.is_(True))
    )
    eligible_rows = (
        await db_session.scalars(
            select(Garment).where(
                Garment.is_system_catalog.is_(True),
                Garment.is_tryon_supported.is_(True),
            )
        )
    ).all()
    repr_count = await db_session.scalar(select(func.count()).select_from(PersonRepresentation))
    asset_count = await db_session.scalar(select(func.count()).select_from(GarmentAsset))

    assert sample_count == 4
    assert garment_count == 31
    assert len(eligible_rows) == 14
    assert all(
        g.category == "upper_body" and g.subcategory in V1_ELIGIBLE_SUBCATEGORIES
        for g in eligible_rows
    )
    assert repr_count == 0
    assert asset_count == 0

    elena = await db_session.get(PersonProfile, deterministic_seed_uuid("p-elena"))
    assert elena is not None
    assert elena.metadata_json["legacy_id"] == "p-elena"
    assert elena.validation_status == "pending_upload"

    shirt = await db_session.get(Garment, deterministic_seed_uuid("g-fs-01"))
    assert shirt is not None
    assert shirt.predicted_attrs_json["legacy_id"] == "g-fs-01"
    assert shirt.extraction_status == "pending_upload"

    # Re-running seed_catalog inside transaction stays idempotent
    counts = await seed_catalog(db_session)
    assert counts == {
        "sample_profiles": 4,
        "catalog_garments": 31,
        "v1_eligible_garments": 14,
    }


@pytest.mark.asyncio
async def test_ownership_and_partial_unique_check_constraints(db_session: AsyncSession) -> None:
    user = await _create_user(db_session, "checks@fitmirror.test")
    profile, repr_row = await _create_profile_and_repr(db_session, user_id=user.id)
    garment = await _create_garment(db_session, owner_user_id=user.id)

    # Sample model cannot have user_id
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                PersonProfile(
                    user_id=user.id,
                    is_sample_model=True,
                    name="Bad Sample",
                    framing_type="upper_body",
                )
            )
            await db_session.flush()

    # Non-sample model must have user_id
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                PersonProfile(
                    user_id=None,
                    is_sample_model=False,
                    name="Orphan Profile",
                    framing_type="upper_body",
                )
            )
            await db_session.flush()

    # System catalog garment cannot have owner_user_id
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                Garment(
                    owner_user_id=user.id,
                    is_system_catalog=True,
                    name="Bad Catalog",
                    category="upper_body",
                    subcategory="T-Shirts",
                )
            )
            await db_session.flush()

    # Non-catalog garment must have owner_user_id
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                Garment(
                    owner_user_id=None,
                    is_system_catalog=False,
                    name="Orphan Garment",
                    category="upper_body",
                    subcategory="T-Shirts",
                )
            )
            await db_session.flush()

    # uq_active_person_repr blocks two is_active=TRUE representations, allows superseded
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                PersonRepresentation(
                    person_profile_id=profile.id,
                    repr_version=2,
                    status="ready",
                    canonical_s3_key="k1",
                    pose_keypoints_s3_key="k2",
                    silhouette_mask_s3_key="k3",
                    torso_bbox_json={},
                    is_active=True,
                )
            )
            await db_session.flush()

    db_session.add(
        PersonRepresentation(
            person_profile_id=profile.id,
            repr_version=2,
            status="superseded",
            canonical_s3_key="k1s",
            pose_keypoints_s3_key="k2s",
            silhouette_mask_s3_key="k3s",
            torso_bbox_json={},
            is_active=False,
        )
    )
    await db_session.flush()

    # uq_jobs_idempotency: allows multiple NULL keys, rejects duplicate non-null key per user
    db_session.add(
        TryOnJob(
            user_id=user.id,
            person_profile_id=profile.id,
            person_repr_id=repr_row.id,
            garment_id=garment.id,
            idempotency_key=None,
            cache_key="0" * 64,
            provider="vertex_ai",
            model_version="virtual-try-on-001",
        )
    )
    db_session.add(
        TryOnJob(
            user_id=user.id,
            person_profile_id=profile.id,
            person_repr_id=repr_row.id,
            garment_id=garment.id,
            idempotency_key="same-key-1",
            cache_key="1" * 64,
            provider="vertex_ai",
            model_version="virtual-try-on-001",
        )
    )
    await db_session.flush()
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                TryOnJob(
                    user_id=user.id,
                    person_profile_id=profile.id,
                    person_repr_id=repr_row.id,
                    garment_id=garment.id,
                    idempotency_key="same-key-1",
                    cache_key="2" * 64,
                    provider="vertex_ai",
                    model_version="virtual-try-on-001",
                )
            )
            await db_session.flush()

    # ck_tryon_jobs_cache_result rejects cache_hit=FALSE with cached_result_id != NULL
    _, result = await _create_job_and_result(
        db_session,
        user_id=user.id,
        profile=profile,
        repr_row=repr_row,
        garment=garment,
    )
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                TryOnJob(
                    user_id=user.id,
                    person_profile_id=profile.id,
                    person_repr_id=repr_row.id,
                    garment_id=garment.id,
                    cache_hit=False,
                    cached_result_id=result.id,
                    cache_key="a" * 64,
                    provider="vertex_ai",
                    model_version="virtual-try-on-001",
                )
            )
            await db_session.flush()


@pytest.mark.asyncio
async def test_composite_foreign_keys_reject_cross_tenant_and_mismatches(
    db_session: AsyncSession,
) -> None:
    alice = await _create_user(db_session, "alice_fk@fitmirror.test")
    bob = await _create_user(db_session, "bob_fk@fitmirror.test")

    alice_p, alice_r = await _create_profile_and_repr(db_session, user_id=alice.id, name="Alice")
    bob_p, bob_r = await _create_profile_and_repr(db_session, user_id=bob.id, name="Bob")
    alice_g = await _create_garment(db_session, owner_user_id=alice.id, name="Alice Tee")
    bob_g = await _create_garment(db_session, owner_user_id=bob.id, name="Bob Tee")

    alice_job, alice_result = await _create_job_and_result(
        db_session, user_id=alice.id, profile=alice_p, repr_row=alice_r, garment=alice_g
    )

    # 1. fk_jobs_repr_profile: repr belongs to Bob's profile, job specifies Alice's profile
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                TryOnJob(
                    user_id=alice.id,
                    person_profile_id=alice_p.id,
                    person_repr_id=bob_r.id,
                    garment_id=alice_g.id,
                    cache_key="b" * 64,
                    provider="vertex_ai",
                    model_version="virtual-try-on-001",
                )
            )
            await db_session.flush()

    # 2. fk_results_job_owner_inputs: mismatched user_id on TryOnResult
    job_extra = TryOnJob(
        user_id=alice.id,
        person_profile_id=alice_p.id,
        person_repr_id=alice_r.id,
        garment_id=alice_g.id,
        cache_key="c" * 64,
        provider="vertex_ai",
        model_version="virtual-try-on-001",
    )
    db_session.add(job_extra)
    await db_session.flush()
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                TryOnResult(
                    job_id=job_extra.id,
                    user_id=bob.id,
                    person_profile_id=alice_p.id,
                    garment_id=alice_g.id,
                    preview_s3_key="unsaved/bad.webp",
                    width_px=768,
                    height_px=1024,
                    expires_at=datetime.now(UTC) + timedelta(days=7),
                )
            )
            await db_session.flush()

    # 3. fk_cache_result_owner: Bob cannot cache Alice's result
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                GenerationCache(
                    cache_key="d" * 64,
                    user_id=bob.id,
                    result_id=alice_result.id,
                    expires_at=datetime.now(UTC) + timedelta(days=7),
                )
            )
            await db_session.flush()

    # 4. fk_tryon_jobs_cached_result_owner: Bob's job cannot reference Alice's cached result
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                TryOnJob(
                    user_id=bob.id,
                    person_profile_id=bob_p.id,
                    person_repr_id=bob_r.id,
                    garment_id=bob_g.id,
                    cache_hit=True,
                    cached_result_id=alice_result.id,
                    cache_key="e" * 64,
                    provider="vertex_ai",
                    model_version="virtual-try-on-001",
                )
            )
            await db_session.flush()

    # 5. fk_outfits_source_result_owner: Bob's outfit cannot reference Alice's result
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                Outfit(
                    user_id=bob.id,
                    name="Stolen Look",
                    person_profile_id=bob_p.id,
                    source_result_id=alice_result.id,
                    saved_image_s3_key=f"saved/{bob.id}/look.webp",
                )
            )
            await db_session.flush()

    # 6. fk_outfit_items_outfit_owner: OutfitItem user_id must match parent Outfit user_id
    alice_outfit = Outfit(
        user_id=alice.id,
        name="Alice Valid Look",
        person_profile_id=alice_p.id,
        source_result_id=alice_result.id,
        saved_image_s3_key=f"saved/{alice.id}/look.webp",
    )
    db_session.add(alice_outfit)
    await db_session.flush()

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                OutfitItem(
                    outfit_id=alice_outfit.id,
                    user_id=bob.id,
                    slot="upper_body",
                    garment_id=bob_g.id,
                )
            )
            await db_session.flush()

    # Keep flake check satisfied on unused variable
    assert alice_job.id is not None


@pytest.mark.asyncio
async def test_triggers_reject_cross_tenant_and_allow_shared_catalog(
    db_session: AsyncSession,
) -> None:
    alice = await _create_user(db_session, "alice_trg@fitmirror.test")
    bob = await _create_user(db_session, "bob_trg@fitmirror.test")

    alice_p, alice_r = await _create_profile_and_repr(db_session, user_id=alice.id, name="Alice")
    alice_p2, alice_r2 = await _create_profile_and_repr(db_session, user_id=alice.id, name="Alice2")
    bob_p, bob_r = await _create_profile_and_repr(db_session, user_id=bob.id, name="Bob")
    alice_g = await _create_garment(db_session, owner_user_id=alice.id, name="Alice Tee")
    bob_g = await _create_garment(db_session, owner_user_id=bob.id, name="Bob Tee")

    # Cross-tenant profile rejected on tryon_jobs INSERT
    with pytest.raises(IntegrityError, match="cross-tenant person_profile_id"):
        async with db_session.begin_nested():
            db_session.add(
                TryOnJob(
                    user_id=alice.id,
                    person_profile_id=bob_p.id,
                    person_repr_id=bob_r.id,
                    garment_id=alice_g.id,
                    cache_key="f" * 64,
                    provider="vertex_ai",
                    model_version="virtual-try-on-001",
                )
            )
            await db_session.flush()

    # Cross-tenant garment rejected on tryon_jobs INSERT
    with pytest.raises(IntegrityError, match="cross-tenant garment_id"):
        async with db_session.begin_nested():
            db_session.add(
                TryOnJob(
                    user_id=alice.id,
                    person_profile_id=alice_p.id,
                    person_repr_id=alice_r.id,
                    garment_id=bob_g.id,
                    cache_key="1" * 64,
                    provider="vertex_ai",
                    model_version="virtual-try-on-001",
                )
            )
            await db_session.flush()

    # Same-user cached_result_id with different profile rejected on tryon_jobs
    _, result_p1 = await _create_job_and_result(
        db_session, user_id=alice.id, profile=alice_p, repr_row=alice_r, garment=alice_g
    )
    with pytest.raises(IntegrityError, match="cached_result_id input/owner mismatch"):
        async with db_session.begin_nested():
            db_session.add(
                TryOnJob(
                    user_id=alice.id,
                    person_profile_id=alice_p2.id,
                    person_repr_id=alice_r2.id,
                    garment_id=alice_g.id,
                    cache_hit=True,
                    cached_result_id=result_p1.id,
                    cache_key="2" * 64,
                    provider="vertex_ai",
                    model_version="virtual-try-on-001",
                )
            )
            await db_session.flush()

    # Cross-tenant profile rejected on outfits; cross-tenant garment on wardrobe/outfit_items
    with pytest.raises(IntegrityError, match="cross-tenant person_profile_id"):
        async with db_session.begin_nested():
            db_session.add(
                Outfit(
                    user_id=alice.id,
                    name="Bad Profile Outfit",
                    person_profile_id=bob_p.id,
                    saved_image_s3_key="saved/bad.webp",
                )
            )
            await db_session.flush()

    with pytest.raises(IntegrityError, match="cross-tenant garment_id"):
        async with db_session.begin_nested():
            db_session.add(WardrobeItem(user_id=alice.id, garment_id=bob_g.id))
            await db_session.flush()

    alice_outfit = Outfit(
        user_id=alice.id,
        name="Alice Valid Outfit",
        person_profile_id=alice_p.id,
        saved_image_s3_key="saved/good.webp",
    )
    db_session.add(alice_outfit)
    await db_session.flush()

    with pytest.raises(IntegrityError, match="cross-tenant garment_id"):
        async with db_session.begin_nested():
            db_session.add(
                OutfitItem(
                    outfit_id=alice_outfit.id,
                    user_id=alice.id,
                    slot="upper_body",
                    garment_id=bob_g.id,
                )
            )
            await db_session.flush()

    # Shared seeded sample profile + shared catalog garment MUST work cleanly for Alice
    elena_id = deterministic_seed_uuid("p-elena")
    shirt_id = deterministic_seed_uuid("g-fs-01")
    elena_repr = PersonRepresentation(
        person_profile_id=elena_id,
        repr_version=99,
        status="ready",
        canonical_s3_key="processed/sample/elena/canonical.webp",
        pose_keypoints_s3_key="processed/sample/elena/pose.json",
        silhouette_mask_s3_key="processed/sample/elena/mask.png",
        torso_bbox_json={"x": 0, "y": 0, "w": 100, "h": 100},
        is_active=True,
    )
    db_session.add(elena_repr)
    await db_session.flush()

    valid_job = TryOnJob(
        user_id=alice.id,
        person_profile_id=elena_id,
        person_repr_id=elena_repr.id,
        garment_id=shirt_id,
        cache_key="3" * 64,
        provider="vertex_ai",
        model_version="virtual-try-on-001",
    )
    db_session.add(valid_job)
    db_session.add(WardrobeItem(user_id=alice.id, garment_id=shirt_id))
    db_session.add(
        OutfitItem(
            outfit_id=alice_outfit.id,
            user_id=alice.id,
            slot="upper_body",
            garment_id=shirt_id,
        )
    )
    await db_session.flush()

    # BEFORE UPDATE guard also rejects mutating a valid job to reference Bob's garment
    with pytest.raises(IntegrityError, match="cross-tenant garment_id"):
        async with db_session.begin_nested():
            valid_job.garment_id = bob_g.id
            await db_session.flush()


@pytest.mark.asyncio
async def test_pg16_column_list_on_delete_set_null_and_cascades(db_session: AsyncSession) -> None:
    user = await _create_user(db_session, "cascade@fitmirror.test")
    profile, repr_row = await _create_profile_and_repr(db_session, user_id=user.id)
    garment = await _create_garment(db_session, owner_user_id=user.id)

    _, result = await _create_job_and_result(
        db_session, user_id=user.id, profile=profile, repr_row=repr_row, garment=garment
    )

    cached_job = TryOnJob(
        user_id=user.id,
        person_profile_id=profile.id,
        person_repr_id=repr_row.id,
        garment_id=garment.id,
        status="succeeded",
        cache_hit=True,
        cached_result_id=result.id,
        cache_key="4" * 64,
        provider="vertex_ai",
        model_version="virtual-try-on-001",
    )
    outfit = Outfit(
        user_id=user.id,
        name="Promoted Outfit",
        person_profile_id=profile.id,
        source_result_id=result.id,
        saved_image_s3_key=f"saved/{user.id}/promoted.webp",
    )
    db_session.add_all([cached_job, outfit])
    await db_session.flush()

    outfit_item = OutfitItem(
        outfit_id=outfit.id,
        user_id=user.id,
        slot="upper_body",
        garment_id=garment.id,
        item_snapshot_json={"name": garment.name},
    )
    deletion_req = DeletionRequest(
        user_id=user.id,
        actor_user_hash="h" * 64,
        target_type="account",
        target_id=user.id,
        sla_deadline_at=datetime.now(UTC) + timedelta(hours=72),
    )
    db_session.add_all([outfit_item, deletion_req])
    await db_session.flush()

    # Delete TryOnResult -> ON DELETE SET NULL (cached_result_id) & (source_result_id) only
    await db_session.execute(delete(TryOnResult).where(TryOnResult.id == result.id))
    await db_session.flush()
    await db_session.refresh(cached_job)
    await db_session.refresh(outfit)
    assert cached_job.user_id == user.id
    assert cached_job.cache_hit is True
    assert cached_job.cached_result_id is None
    assert outfit.user_id == user.id
    assert outfit.source_result_id is None

    # Delete Garment -> outfit_items.garment_id becomes NULL while snapshot remains
    await db_session.execute(delete(Garment).where(Garment.id == garment.id))
    await db_session.flush()
    db_session.expire(outfit_item)
    refreshed_item = await db_session.get(OutfitItem, (outfit.id, "upper_body"))
    assert refreshed_item is not None
    assert refreshed_item.garment_id is None
    assert refreshed_item.item_snapshot_json == {"name": "User Test Tee"}

    # Delete User -> deletion_requests.user_id becomes NULL while audit record stays; profile gone
    del_id = deletion_req.id
    profile_id = profile.id
    await db_session.execute(delete(User).where(User.id == user.id))
    await db_session.flush()
    db_session.expire_all()
    refreshed_del = await db_session.get(DeletionRequest, del_id)
    assert refreshed_del is not None
    assert refreshed_del.user_id is None
    assert await db_session.get(PersonProfile, profile_id) is None
