"""Replay keyed JSON POST responses inside the shop's existing transaction."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Connection, text


@dataclass(frozen=True)
class KeyedRequest:
    key: str
    method: str
    path: str
    body_hash: str


async def _keyed_request(
    request: Request,
    key: Annotated[str | None, Header(
        alias="Idempotency-Key", min_length=1, max_length=255,
        description="Optional shop-scoped retry key. Use the same path and identical body "
        "on retry to replay the stored status and JSON response. Reuse with a different "
        "path or body returns 422. Keys are eligible for nightly removal after 24 hours.",
    )] = None,
) -> KeyedRequest | None:
    if key is None:
        return None
    return KeyedRequest(key, request.method, request.url.path, sha256(await request.body()).hexdigest())


OptionalKey = Annotated[KeyedRequest | None, Depends(_keyed_request)]


def idempotent_post[T: BaseModel](
    connection: Connection,
    request: KeyedRequest | None,
    success_status: int,
    work: Callable[[], T],
) -> T | JSONResponse:
    if request is None:
        return work()

    shop = connection.execute(text("SELECT id FROM public.organisations")).scalar_one_or_none()
    if shop is None:
        return work()  # Preserve the endpoint's normal response for unscoped requests.

    params = {
        "shop": shop, "key": request.key, "method": request.method,
        "path": request.path, "hash": request.body_hash,
    }
    while True:
        # A conflicting insert waits for the other transaction to commit or roll back.
        reserved = connection.execute(text("""
            INSERT INTO public.idempotency_keys
                (organisation_id, key, request_method, request_path, request_hash)
            VALUES (:shop, :key, :method, :path, :hash)
            ON CONFLICT (organisation_id, key) DO NOTHING RETURNING key
        """), params).scalar_one_or_none()
        if reserved is not None:
            break

        # At READ COMMITTED this new statement sees the committed response. If nightly
        # cleanup removed the key in between, try reserving it again.
        stored = connection.execute(text("""
            SELECT request_method, request_path, request_hash, response_status, response_body
            FROM public.idempotency_keys WHERE organisation_id = :shop AND key = :key
            FOR KEY SHARE
        """), params).one_or_none()
        if stored is not None:
            if tuple(stored[:3]) != (request.method, request.path, request.body_hash):
                raise HTTPException(422, "Idempotency-Key already used with a different request")
            return JSONResponse(stored.response_body, status_code=stored.response_status)

    try:
        # A business rejection is replayable, but must not commit any partial work.
        with connection.begin_nested():
            body = jsonable_encoder(work())
        status = success_status
    except HTTPException as exc:
        if not 400 <= exc.status_code < 500:
            raise
        status, body = exc.status_code, {"detail": exc.detail}

    stored_body = connection.execute(text("""
        UPDATE public.idempotency_keys
        SET response_status = :status, response_body = CAST(:body AS jsonb)
        WHERE organisation_id = :shop AND key = :key
        RETURNING response_body
    """), {**params, "status": status, "body": json.dumps(body)}).scalar_one()
    return JSONResponse(stored_body, status_code=status)
