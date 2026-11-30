"""Mailbox records for the storage contract.

Their unique values are sub-attributes and multi-valued attributes, each
covered by a unique constraint.
"""

import datetime
import uuid

from scim2_server.testing import Mailbox
from sqlalchemy import Computed
from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column
from sqlalchemy.orm import relationship

from scim2_sqlalchemy import Many
from scim2_sqlalchemy import ResourceMapping
from scim2_sqlalchemy import comparison_key

from .models import MAPPINGS
from .models import Base


class MailboxRecord(Base):
    """A mailbox whose addresses and aliases are in child tables."""

    __tablename__ = "mailboxes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    display_name: Mapped[str | None]
    owner: Mapped[str | None]
    owner_key: Mapped[str | None] = mapped_column(
        Computed(comparison_key("owner"), persisted=True), unique=True
    )
    owner_display: Mapped[str | None]
    created: Mapped[datetime.datetime]
    last_modified: Mapped[datetime.datetime]
    version: Mapped[int] = mapped_column()

    addresses: Mapped[list["AddressRecord"]] = relationship(
        cascade="all, delete-orphan", order_by="AddressRecord.id"
    )
    aliases: Mapped[list["AliasRecord"]] = relationship(
        cascade="all, delete-orphan", order_by="AliasRecord.id"
    )

    __mapper_args__ = {"version_id_col": version}


class AddressRecord(Base):
    __tablename__ = "mailbox_addresses"

    id: Mapped[int] = mapped_column(primary_key=True)
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE")
    )
    value: Mapped[str | None]
    value_key: Mapped[str | None] = mapped_column(
        Computed(comparison_key("value"), persisted=True), unique=True
    )
    type: Mapped[str | None]


class AliasRecord(Base):
    __tablename__ = "mailbox_aliases"

    id: Mapped[int] = mapped_column(primary_key=True)
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE")
    )
    value: Mapped[str] = mapped_column(unique=True)


def mailboxes_mapping(changes=None):
    """Return a mapping of the mailboxes, with some paths changed."""
    attributes = {
        "id": MailboxRecord.id,
        "displayName": MailboxRecord.display_name,
        "addresses": Many(
            MailboxRecord.addresses,
            {"value": AddressRecord.value, "type": AddressRecord.type},
        ),
        "aliases": Many(MailboxRecord.aliases, AliasRecord.value),
        "owner.value": MailboxRecord.owner,
        "owner.display": MailboxRecord.owner_display,
        "meta.created": MailboxRecord.created,
        "meta.lastModified": MailboxRecord.last_modified,
    }
    attributes |= changes or {}
    return ResourceMapping(
        Mailbox, MailboxRecord, attributes, version=MailboxRecord.version
    )


MAILBOX_MAPPINGS = MAPPINGS | {"Mailbox": mailboxes_mapping()}
"""The mappings of the storage contract, with the mailboxes of the tests of uniqueness."""
