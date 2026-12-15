"""Resolve catalog tag labels using the shared normalization rules."""

from sqlmodel import Session, select

from gif_finder.models import Tag
from gif_finder.schemas.imports import normalize_tag


def resolve_tags(session: Session, labels: tuple[str, ...]) -> list[Tag]:
    normalized = {normalize_tag(label): label for label in labels}
    tags = {
        tag.normalized_name: tag
        for tag in session.exec(select(Tag).where(Tag.normalized_name.in_(normalized)))
    }
    for name, label in normalized.items():
        if name not in tags:
            tags[name] = Tag(name=label, normalized_name=name)
            session.add(tags[name])
    session.flush()
    return [tags[name] for name in normalized]
