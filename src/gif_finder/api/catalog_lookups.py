"""Manage shared catalog tags and author attributions."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import delete, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from gif_finder.api.catalog import CatalogSession
from gif_finder.models import Author, Tag
from gif_finder.schemas.catalog import (
    AuthorRecord,
    AuthorUpdate,
    AuthorWrite,
    LookupQuery,
    Page,
    TagRecord,
    TagWrite,
)
from gif_finder.schemas.imports import normalize_tag
from gif_finder.services.catalog import paginate

tags = APIRouter(prefix="/api/v1/tags", tags=["Tags"])
authors = APIRouter(prefix="/api/v1/authors", tags=["Authors"])


def _lookup[T: (Author, Tag)](session: Session, model: type[T], record_id: UUID) -> T:
    record = session.get(model, record_id)
    if record is None:
        raise HTTPException(404, f"{model.__name__} not found")
    return record


def _delete_unused(session: Session, model: type[Author] | type[Tag], record_id: UUID) -> Response:
    try:
        with session.begin():
            removed = session.execute(
                delete(model).where(model.id == record_id).returning(model.id)
            ).scalar_one_or_none()
            if removed is None:
                raise HTTPException(404, f"{model.__name__} not found")
    except IntegrityError:
        raise HTTPException(409, f"{model.__name__} is assigned to media") from None
    return Response(status_code=204)


@tags.get("")
def list_tags(filters: Annotated[LookupQuery, Query()], session: CatalogSession) -> Page[TagRecord]:
    query = select(Tag).order_by(Tag.normalized_name, Tag.id)
    if filters.q:
        query = query.where(Tag.normalized_name.contains(normalize_tag(filters.q), autoescape=True))
    rows, total = paginate(session, query, filters)
    return Page[TagRecord](items=rows, total=total, limit=filters.limit, offset=filters.offset)


@tags.post("", status_code=201, max_body_size=4096)
def create_tag(body: TagWrite, session: CatalogSession) -> TagRecord:
    try:
        with session.begin():
            tag = Tag(name=body.name, normalized_name=normalize_tag(body.name))
            session.add(tag)
            session.flush()
            return TagRecord.model_validate(tag)
    except IntegrityError:
        raise HTTPException(409, "A tag with this name already exists") from None


@tags.get("/{tag_id}")
def get_tag(tag_id: UUID, session: CatalogSession) -> TagRecord:
    return TagRecord.model_validate(_lookup(session, Tag, tag_id))


@tags.patch("/{tag_id}", max_body_size=4096)
def rename_tag(tag_id: UUID, body: TagWrite, session: CatalogSession) -> TagRecord:
    try:
        with session.begin():
            tag = session.scalars(
                update(Tag)
                .where(Tag.id == tag_id)
                .values(name=body.name, normalized_name=normalize_tag(body.name))
                .returning(Tag)
            ).one_or_none()
            if tag is None:
                raise HTTPException(404, "Tag not found")
            return TagRecord.model_validate(tag)
    except IntegrityError:
        raise HTTPException(409, "A tag with this name already exists") from None


@tags.delete("/{tag_id}", status_code=204)
def delete_tag(tag_id: UUID, session: CatalogSession) -> Response:
    return _delete_unused(session, Tag, tag_id)


@authors.get("")
def list_authors(
    filters: Annotated[LookupQuery, Query()], session: CatalogSession
) -> Page[AuthorRecord]:
    query = select(Author).order_by(Author.discord_username, Author.id)
    if filters.q:
        query = query.where(
            or_(
                Author.discord_username.icontains(filters.q, autoescape=True),
                Author.discord_user_id.contains(filters.q, autoescape=True),
            )
        )
    rows, total = paginate(session, query, filters)
    return Page[AuthorRecord](items=rows, total=total, limit=filters.limit, offset=filters.offset)


@authors.post("", status_code=201, max_body_size=4096)
def create_author(body: AuthorWrite, session: CatalogSession) -> AuthorRecord:
    try:
        with session.begin():
            author = Author(**body.model_dump())
            session.add(author)
            session.flush()
            return AuthorRecord.model_validate(author)
    except IntegrityError:
        raise HTTPException(409, "A record for this Discord user ID already exists") from None


@authors.get("/{author_id}")
def get_author(author_id: UUID, session: CatalogSession) -> AuthorRecord:
    return AuthorRecord.model_validate(_lookup(session, Author, author_id))


@authors.patch("/{author_id}", max_body_size=4096)
def edit_author(author_id: UUID, body: AuthorUpdate, session: CatalogSession) -> AuthorRecord:
    values = body.model_dump(exclude_unset=True)
    if not values:
        return AuthorRecord.model_validate(_lookup(session, Author, author_id))
    try:
        with session.begin():
            author = session.scalars(
                update(Author).where(Author.id == author_id).values(**values).returning(Author)
            ).one_or_none()
            if author is None:
                raise HTTPException(404, "Author not found")
            return AuthorRecord.model_validate(author)
    except IntegrityError:
        raise HTTPException(409, "A record for this Discord user ID already exists") from None


@authors.delete("/{author_id}", status_code=204)
def delete_author(author_id: UUID, session: CatalogSession) -> Response:
    return _delete_unused(session, Author, author_id)
