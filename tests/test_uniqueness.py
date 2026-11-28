import uuid
import warnings
from typing import Annotated

import pytest
from scim2_models import URN
from scim2_models import CaseExact
from scim2_models import Email
from scim2_models import Extension
from scim2_models import Group
from scim2_models import GroupMember
from scim2_models import Mutability
from scim2_models import Resource
from scim2_models import Returned
from scim2_models import Uniqueness
from scim2_models import UniquenessException
from scim2_models import User
from sqlalchemy import Column
from sqlalchemy import Computed
from sqlalchemy import ForeignKey
from sqlalchemy import Index
from sqlalchemy import MetaData
from sqlalchemy import String
from sqlalchemy import Table
from sqlalchemy import UniqueConstraint
from sqlalchemy import func
from sqlalchemy import literal_column
from sqlalchemy.dialects import mysql
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects import sqlite
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import column_property
from sqlalchemy.orm import mapped_column
from sqlalchemy.orm import relationship
from sqlalchemy.schema import CreateTable

from scim2_sqlalchemy import Link
from scim2_sqlalchemy import Many
from scim2_sqlalchemy import ResourceMapping
from scim2_sqlalchemy import SqlAlchemyStorage
from scim2_sqlalchemy import UniqueConstraintWarning
from scim2_sqlalchemy import comparison_key

from .models import Base
from .models import GroupRecord
from .models import UserRecord
from .models import users_mapping

SEALED = "urn:example:params:scim:schemas:extension:sealed:2.0:User"


class Sealed(Extension):
    __schema__ = URN(SEALED)

    code: Annotated[str | None, Returned.never, Uniqueness.server] = None


class Badge(Resource):
    """A badge whose code differs from the others, case included."""

    __schema__ = URN("urn:example:scim:schemas:2.0:Badge")

    code: Annotated[str | None, Uniqueness.server, CaseExact.true] = None


class TeamMember(GroupMember):
    value: Annotated[
        str | None, Mutability.immutable, CaseExact.true, Uniqueness.server
    ] = None


class Team(Group):
    """A group whose members belong to no other team, and whose leader leads no other team."""

    members: list[TeamMember] | None = None
    leader: TeamMember | None = None


class Records(DeclarativeBase):
    """Records that only the checks of the mappings read, without tables in the database."""


class BadgeRecord(Records):
    __tablename__ = "badges"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str | None]
    unique_code: Mapped[str | None] = mapped_column(unique=True)
    indexed_code: Mapped[str | None]
    constrained_code: Mapped[str | None]
    paired_code: Mapped[str | None]

    __table_args__ = (
        Index("badges_indexed_code", "indexed_code", unique=True),
        UniqueConstraint("constrained_code"),
        UniqueConstraint("code", "paired_code"),
    )


BadgeRecord.upper_code = column_property(func.upper(BadgeRecord.code))


class KeyedBadgeRecord(Records):
    __tablename__ = "keyed_badges"

    code: Mapped[str] = mapped_column(primary_key=True)


class PersonRecord(Records):
    __tablename__ = "people"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str | None]
    unique_name: Mapped[str | None] = mapped_column(unique=True)
    name_key: Mapped[str | None] = mapped_column(
        Computed(comparison_key("name"), persisted=True), unique=True
    )
    shared_key: Mapped[str | None] = mapped_column(
        Computed(comparison_key("unique_name"))
    )
    other_key: Mapped[str | None] = mapped_column(
        Computed(func.lower(literal_column("unique_name")), persisted=True),
        unique=True,
    )


team_members = Table(
    "team_members",
    Records.metadata,
    Column("team_id", ForeignKey("teams.id"), primary_key=True),
    Column("person_id", ForeignKey("people.id"), primary_key=True),
)

exclusive_team_members = Table(
    "exclusive_team_members",
    Records.metadata,
    Column("team_id", ForeignKey("teams.id"), primary_key=True),
    Column("person_id", ForeignKey("people.id"), primary_key=True, unique=True),
)


class TeamRecord(Records):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    leader_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"))
    sole_leader_id: Mapped[int | None] = mapped_column(
        ForeignKey("people.id"), unique=True
    )

    members: Mapped[list[PersonRecord]] = relationship(secondary=team_members)
    exclusive_members: Mapped[list[PersonRecord]] = relationship(
        secondary=exclusive_team_members
    )
    leader: Mapped[PersonRecord | None] = relationship(foreign_keys=[leader_id])
    sole_leader: Mapped[PersonRecord | None] = relationship(
        foreign_keys=[sole_leader_id]
    )
    badges: Mapped[list["TeamBadgeRecord"]] = relationship()


class TeamBadgeRecord(Records):
    __tablename__ = "team_badges"

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    code: Mapped[str | None] = mapped_column(unique=True)


def unconstrained(model, record, attributes, others=None):
    """Return the warnings of a storage serving a mapping, with the mappings it links to."""
    mapping = ResourceMapping(model, record, attributes)
    mappings = {"Tested": mapping} | (others or {})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        SqlAlchemyStorage(mappings, lambda: None, version_key=b"key")
    return [
        str(warning.message)
        for warning in caught
        if issubclass(warning.category, UniqueConstraintWarning)
    ]


def linked_mappings():
    """Return the mappings the teams link to."""
    return {
        "User": ResourceMapping(
            User, PersonRecord, {"id": PersonRecord.id, "userName": PersonRecord.name}
        ),
        "Badge": ResourceMapping(
            Badge,
            TeamBadgeRecord,
            {"id": TeamBadgeRecord.id, "code": TeamBadgeRecord.code},
        ),
    }


def test_a_unique_value_hidden_from_clients_is_refused():
    """A 409 on the code would tell that another user holds it."""
    with pytest.raises(ValueError, match="hidden from clients"):
        ResourceMapping(
            User[Sealed],
            UserRecord,
            {
                "id": UserRecord.id,
                "userName": UserRecord.user_name,
                f"{SEALED}:code": UserRecord.nick_name,
            },
        )


@pytest.mark.parametrize(
    "column",
    ["unique_code", "indexed_code", "constrained_code"],
)
def test_a_case_exact_attribute_needs_a_unique_constraint_on_its_column(column):
    """A unique column, a unique index and a unique constraint each cover the code."""
    attributes = {"id": BadgeRecord.id, "code": getattr(BadgeRecord, column)}

    assert unconstrained(Badge, BadgeRecord, attributes) == []


def test_the_primary_key_covers_a_unique_attribute():
    """The code of a badge is also its identifier."""
    attributes = {"id": KeyedBadgeRecord.code, "code": KeyedBadgeRecord.code}

    assert unconstrained(Badge, KeyedBadgeRecord, attributes) == []


@pytest.mark.parametrize("column", ["code", "upper_code"])
def test_a_case_exact_attribute_without_constraint_warns(column):
    """The constraint on two columns lets two badges share a code, and a SQL expression has no constraint at all."""
    attributes = {"id": BadgeRecord.id, "code": getattr(BadgeRecord, column)}

    assert unconstrained(Badge, BadgeRecord, attributes) == [
        "No unique constraint covers the unique attribute "
        "urn:example:scim:schemas:2.0:Badge:code, "
        "so two resources can hold the same value"
    ]


def test_an_attribute_ignoring_the_case_is_covered_by_its_comparison_key():
    attributes = {"id": PersonRecord.id, "userName": PersonRecord.name}

    assert unconstrained(User, PersonRecord, attributes) == []


def test_an_attribute_ignoring_the_case_needs_more_than_a_unique_column():
    """The unique column accepts bjensen and BJensen, which the filters find equal.

    Its comparison key is not unique, and the unique lowered column is not the
    comparison key.
    """
    attributes = {"id": PersonRecord.id, "userName": PersonRecord.unique_name}

    assert len(unconstrained(User, PersonRecord, attributes)) == 1


@pytest.mark.parametrize(
    ("path", "link"),
    [
        ("members", Link(TeamRecord.exclusive_members, "User", type="User")),
        ("leader", Link(TeamRecord.sole_leader, "User", type="User")),
        ("members", Link(TeamRecord.badges, "Badge", type="Badge")),
    ],
    ids=["unique member", "unique foreign key", "foreign key to the team"],
)
def test_a_unique_link_is_covered_by_its_foreign_key(path, link):
    """A record holding the foreign key to its team belongs to one team."""
    attributes = {"id": TeamRecord.id, path: link}

    assert unconstrained(Team, TeamRecord, attributes, linked_mappings()) == []


@pytest.mark.parametrize(
    ("path", "link"),
    [
        ("members", Link(TeamRecord.members, "User", type="User")),
        ("leader", Link(TeamRecord.leader, "User", type="User")),
    ],
    ids=["member", "foreign key"],
)
def test_a_unique_link_whose_foreign_key_repeats_warns(path, link):
    """A person can be a member, or the leader, of two teams."""
    attributes = {"id": TeamRecord.id, path: link}

    assert len(unconstrained(Team, TeamRecord, attributes, linked_mappings())) == 1


exclusive_membership = Table(
    "exclusive_membership",
    Base.metadata,
    Column("group_id", ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "user_id",
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        unique=True,
    ),
)


class ExclusiveGroupRecord(Base):
    """The groups, whose members belong to one group at most."""

    __table__ = GroupRecord.__table__
    __mapper_args__ = {"version_id_col": __table__.c.version}

    members: Mapped[list[UserRecord]] = relationship(secondary=exclusive_membership)


def test_a_unique_member_belongs_to_one_group(storage_factory, user_type, group_type):
    """The constraint on the member column refuses a user in a second team."""
    teams = ResourceMapping(
        Team,
        ExclusiveGroupRecord,
        {
            "id": ExclusiveGroupRecord.id,
            "displayName": ExclusiveGroupRecord.display_name,
            "members": Link(ExclusiveGroupRecord.members, "User", type="User"),
            "meta.created": ExclusiveGroupRecord.created,
            "meta.lastModified": ExclusiveGroupRecord.last_modified,
        },
        version=ExclusiveGroupRecord.version,
    )
    users = users_mapping({"groups": None})
    storage = storage_factory({"User": users, "Group": teams})
    bjensen = storage.create(user_type, User(user_name="bjensen"))
    member = TeamMember(value=bjensen.id, type="User")
    team = storage.create(group_type, Team(display_name="Sales", members=[member]))
    team.display_name = "Marketing"

    assert storage.update(group_type, team).display_name == "Marketing"
    with pytest.raises(UniquenessException):
        storage.create(group_type, Team(display_name="Support", members=[member]))


class ExclusiveEmailRecord(Base):
    """An email that the application refuses to give to two users, though SCIM does not."""

    __tablename__ = "exclusive_emails"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    value: Mapped[str | None] = mapped_column(unique=True)


class ExclusiveEmailUserRecord(Base):
    """The users, whose emails no other user holds."""

    __table__ = UserRecord.__table__
    __mapper_args__ = {"version_id_col": __table__.c.version}

    emails: Mapped[list[ExclusiveEmailRecord]] = relationship(
        cascade="all, delete-orphan", order_by=ExclusiveEmailRecord.id
    )


def test_a_constraint_of_the_application_gives_a_409_without_attribute(
    storage_factory, user_type
):
    """emails.value is not unique in SCIM, so the 409 tells no attribute."""
    users = ResourceMapping(
        User,
        ExclusiveEmailUserRecord,
        {
            "id": ExclusiveEmailUserRecord.id,
            "userName": ExclusiveEmailUserRecord.user_name,
            "emails": Many(
                ExclusiveEmailUserRecord.emails, {"value": ExclusiveEmailRecord.value}
            ),
            "meta.created": ExclusiveEmailUserRecord.created,
            "meta.lastModified": ExclusiveEmailUserRecord.last_modified,
        },
        version=ExclusiveEmailUserRecord.version,
    )
    storage = storage_factory({"User": users})
    emails = [Email(value="babs@example.com")]
    storage.create(user_type, User(user_name="bjensen", emails=emails))

    with pytest.raises(UniquenessException) as error:
        storage.create(user_type, User(user_name="babs", emails=emails))

    assert error.value.detail == UniquenessException().detail


def test_a_409_tells_the_attribute_that_ignores_the_case(storage, user_type):
    """The unique column computed from the comparison key refuses BJensen."""
    storage.create(user_type, User(user_name="bjensen"))

    with pytest.raises(
        UniquenessException, match="^Uniqueness conflict with attribute userName$"
    ):
        storage.create(user_type, User(user_name="BJensen"))


@pytest.mark.parametrize(
    ("dialect", "expected"),
    [
        (postgresql.dialect(), 'normalize("userName", NFC)'),
        (mysql.dialect(is_mariadb=True), "CONVERT(`userName` USING utf8mb4)"),
        (sqlite.dialect(), 'lower("userName")'),
    ],
    ids=["postgresql", "mariadb", "sqlite"],
)
def test_the_comparison_key_quotes_its_column(dialect, expected):
    """Unquoted, PostgreSQL would read the column username."""
    table = Table(
        "accounts",
        MetaData(),
        Column("userName", String(255)),
        Column("key", String(255), Computed(comparison_key("userName"))),
    )

    assert expected in str(CreateTable(table).compile(dialect=dialect))


def test_a_409_tells_no_attribute_read_through_a_sql_expression():
    """No column holds the upper code, so a constraint refusing it names another column."""
    mapping = ResourceMapping(
        Badge, BadgeRecord, {"id": BadgeRecord.id, "code": BadgeRecord.upper_code}
    )

    assert list(mapping._unique_columns()) == [(BadgeRecord.__table__, "id")]
