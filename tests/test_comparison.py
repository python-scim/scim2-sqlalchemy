import unicodedata
import uuid
import warnings

import pytest
from scim2_models import EnterpriseUser
from scim2_models import ResourceType
from scim2_models import ScimPolicy
from scim2_models import ScimProvider
from scim2_models import SearchRequest
from scim2_models import UniquenessException
from scim2_models import User
from scim2_models import default_comparison_key
from scim2_server.utils import load_default_service_provider_config
from sqlalchemy import String
from sqlalchemy import Uuid
from sqlalchemy import literal
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy.dialects import mssql
from sqlalchemy.dialects import mysql
from sqlalchemy.types import TypeDecorator

from scim2_sqlalchemy.comparison import _CodePoints
from scim2_sqlalchemy.comparison import _comparator
from scim2_sqlalchemy.mapping import _UuidText
from scim2_sqlalchemy.query import _search_statements

from .models import GROUPS
from .models import USERS

UserModel = User[EnterpriseUser]


def strict_key(binding, value):
    """Fold the case fully, and refuse the strings holding an exclamation mark."""
    if "!" in value:
        raise ValueError("'!' cannot be compared")
    value = unicodedata.normalize("NFC", value)
    return value if binding.case_exact else value.casefold()


@pytest.fixture
def strict_provider() -> ScimProvider:
    """Return a provider whose policy compares strings with strict_key."""
    return ScimProvider.from_discovery(
        [*USERS.schemas(), *GROUPS.schemas()],
        [
            ResourceType.from_resource(USERS.model),
            ResourceType.from_resource(GROUPS.model),
        ],
        config=load_default_service_provider_config(),
        policy=ScimPolicy(comparison_key=strict_key),
    )


def user_names(storage, resource_type, **parameters):
    page = storage.search([resource_type], SearchRequest(**parameters))
    return [resource.user_name for resource in page.resources]


def test_a_decomposed_value_matches_its_composed_form(storage, user_type, database_url):
    """Both sides are normalized to NFC, whatever form the value was written in."""
    if database_url.startswith("mariadb"):
        pytest.skip("MariaDB has no normalize(): a stored value keeps its form")
    storage.create(user_type, UserModel(user_name="Jose\u0301"))

    assert user_names(storage, user_type, filter='userName eq "José"') == ["Jose\u0301"]


def test_a_decomposed_value_is_taken_on_postgresql(storage, user_type, database_url):
    """The comparison key of PostgreSQL normalizes the values to NFC."""
    if not database_url.startswith("postgresql"):
        pytest.skip("SQLite and MariaDB do not normalize the values in their index")
    storage.create(user_type, UserModel(user_name="José"))

    with pytest.raises(UniquenessException):
        storage.create(user_type, UserModel(user_name="Jose\u0301"))


def test_a_decomposed_value_is_new_for_the_index_of_sqlite_and_mariadb(
    storage, user_type, database_url
):
    """The filters find José in both forms, but the unique column holds each form as written."""
    if database_url.startswith("postgresql"):
        pytest.skip("PostgreSQL normalizes the values in its index")
    storage.create(user_type, UserModel(user_name="José"))

    storage.create(user_type, UserModel(user_name="Jose\u0301"))


@pytest.mark.parametrize(
    ("filter", "expected"),
    [
        ('externalId sw "AB"', []),
        ('externalId co "B"', []),
        ('externalId ew "BC"', []),
        ('externalId sw "ab"', ["bjensen"]),
        ('externalId co "b"', ["bjensen"]),
        ('externalId ew "bc"', ["bjensen"]),
    ],
)
def test_a_case_exact_attribute_keeps_its_case_in_substrings(
    storage, user_type, filter, expected
):
    """SQLite ignores the case of ASCII letters in LIKE, which a caseExact attribute must not."""
    storage.create(user_type, UserModel(user_name="bjensen", external_id="abc"))

    assert user_names(storage, user_type, filter=filter) == expected


@pytest.mark.parametrize(
    ("filter", "expected"),
    [
        ('userName eq "bob "', []),
        ('externalId eq "bob "', []),
        ('userName lt "bob "', ["bob"]),
    ],
)
def test_trailing_spaces_count(storage, user_type, filter, expected):
    """A value with trailing spaces is another value, as in scim2-models, though MariaDB ignores them by default."""
    storage.create(user_type, UserModel(user_name="bob", external_id="bob"))

    assert user_names(storage, user_type, filter=filter) == expected


@pytest.mark.parametrize("filter", ['userName ew "xbob"', 'userName sw "bobx"'])
def test_a_fragment_longer_than_the_value_matches_nothing(storage, user_type, filter):
    """A value cannot start or end with a longer string."""
    storage.create(user_type, UserModel(user_name="bob"))

    assert user_names(storage, user_type, filter=filter) == []


@pytest.mark.parametrize(
    ("filter", "expected"),
    [
        ('userName eq "a!"', []),
        ('userName ne "a!"', ["alice"]),
        ('userName co "!"', []),
        ('not (userName co "!")', ["alice"]),
        ('userName gt "a!"', []),
    ],
)
def test_an_operand_the_key_refuses_equals_nothing(
    storage_factory, strict_provider, user_type, filter, expected
):
    """A string the policy cannot prepare is equal to no other value, so only ne holds."""
    storage = storage_factory(provider=strict_provider)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        storage.create(user_type, UserModel(user_name="alice"))

        assert user_names(storage, user_type, filter=filter) == expected


def test_sqlite_compares_with_the_key_of_the_policy(
    storage_factory, strict_provider, user_type, database_url
):
    """SQLite calls the comparison key of the policy, so the comparison is exact."""
    if not database_url.startswith("sqlite"):
        pytest.skip("Only SQLite calls the comparison key of the policy")
    storage = storage_factory(provider=strict_provider)
    storage.create(user_type, UserModel(user_name="Straße"))

    assert user_names(storage, user_type, filter='userName eq "STRASSE"') == ["Straße"]


def test_the_index_of_sqlite_only_lowers_ascii_letters(
    storage, user_type, database_url
):
    """The filters find Élise and élise equal, but lower() of SQLite keeps É."""
    if not database_url.startswith("sqlite"):
        pytest.skip("PostgreSQL and MariaDB lower every letter")
    storage.create(user_type, UserModel(user_name="Élise"))

    storage.create(user_type, UserModel(user_name="élise"))

    with pytest.raises(UniquenessException):
        storage.create(user_type, UserModel(user_name="éLISE"))


@pytest.fixture
def refused_value(storage_factory, user_type, database_url):
    """Store a user whose name the strict key refuses, between two others."""
    if not database_url.startswith("sqlite"):
        pytest.skip("Only SQLite calls the comparison key of the policy")
    for name in ("alice", "bad!", "zed"):
        storage_factory().create(user_type, UserModel(user_name=name))


@pytest.mark.parametrize(
    ("filter", "expected"),
    [('userName ne "alice"', ["bad!", "zed"]), ('userName co "a"', ["alice"])],
)
def test_a_stored_value_the_key_refuses_equals_nothing(
    refused_value, storage_factory, strict_provider, user_type, filter, expected
):
    """A stored string the policy cannot prepare matches ne only."""
    storage = storage_factory(provider=strict_provider)

    assert sorted(user_names(storage, user_type, filter=filter)) == expected


@pytest.mark.parametrize(
    ("order", "expected"),
    [("ascending", ["alice", "zed", "bad!"]), ("descending", ["bad!", "zed", "alice"])],
)
def test_a_stored_value_the_key_refuses_sorts_as_missing(
    refused_value, storage_factory, strict_provider, user_type, order, expected
):
    """A stored string the policy cannot prepare sorts with the missing values."""
    storage = storage_factory(provider=strict_provider)

    names = user_names(storage, user_type, sort_by="userName", sort_order=order)

    assert names == expected


def test_a_database_without_the_key_warns(
    storage_factory, strict_provider, user_type, database_url
):
    """Outside SQLite, a comparison key other than the default one is only approached."""
    storage = storage_factory(provider=strict_provider)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        user_names(storage, user_type, filter='userName eq "bjensen"')

    assert bool(caught) is not database_url.startswith("sqlite")


@pytest.mark.parametrize(
    ("filter", "expected"),
    [
        ('userName eq "A"', "lower(users.user_name) = lower('A')"),
        ('externalId eq "A"', "users.external_id = 'A'"),
        (
            'userName co "a%"',
            "lower(users.user_name) LIKE '%' + lower('a/%') + '%' ESCAPE '/'",
        ),
    ],
)
def test_another_database_lowers_both_sides(filter, expected):
    """A database other than SQLite, PostgreSQL and MariaDB compares with its own lower()."""
    comparator = _comparator(mssql.dialect(), ScimPolicy(), [USERS])
    count, _ = _search_statements(USERS, SearchRequest(filter=filter), comparator)

    sql = count.compile(dialect=mssql.dialect(), compile_kwargs={"literal_binds": True})

    assert expected in str(sql)


def mariadb_dialect(is_mariadb, version):
    dialect = mysql.dialect(is_mariadb=is_mariadb)
    dialect.server_version_info = version
    return dialect


@pytest.mark.parametrize(
    "dialect",
    [
        mariadb_dialect(is_mariadb=False, version=(8, 4, 0)),
        mariadb_dialect(is_mariadb=True, version=(10, 6, 0)),
        mariadb_dialect(is_mariadb=True, version=None),
    ],
    ids=["MySQL", "MariaDB before 10.10", "MariaDB of an unknown version"],
)
def test_mysql_and_old_mariadb_are_refused(dialect):
    """Their collations cannot compare strings by code point while lowering recent letters."""
    with pytest.raises(ValueError, match="MariaDB 10.10"):
        _comparator(dialect, ScimPolicy(), [USERS])


def test_mariadb_is_reached_through_the_mysql_dialect():
    """A mysql URL to a MariaDB server compares strings as MariaDB does."""
    comparator = _comparator(
        mariadb_dialect(is_mariadb=True, version=(11, 4, 0)), ScimPolicy(), [USERS]
    )

    assert isinstance(comparator, _CodePoints)


@pytest.mark.parametrize(
    "value",
    [
        "BJensen",
        "ÉLISE",
        "JOSE\u0301",
        "Straße",
        "ǅungla",
        "ＢＪＥＮＳＥＮ",
        "Ⅻ",
        "Ω",
    ],
)
def test_the_database_approaches_the_default_key(session, database_url, value):
    """PostgreSQL and MariaDB give the form of the default key, except for a few letters such as İ and the final sigma."""
    if database_url.startswith("sqlite"):
        pytest.skip("SQLite calls the comparison key itself")
    column = next(
        column
        for column in USERS._string_columns()
        if column.binding.urn.endswith(":userName")
    )
    comparator = _comparator(session.connection().dialect, ScimPolicy(), [USERS])
    expression = comparator.operand(column, value)

    assert session.scalar(select(expression)) == default_comparison_key(
        column.binding, value
    )


LINGUISTIC_COLLATIONS = {
    "postgresql": 'ALTER TABLE users ALTER COLUMN display_name TYPE varchar COLLATE "und-x-icu"',
    "mariadb": "ALTER TABLE users MODIFY display_name VARCHAR(255) COLLATE utf8mb4_uca1400_as_ci",
}
"""The statement giving the display names of the users a collation that orders é before f."""


@pytest.mark.parametrize(
    ("parameters", "expected"),
    [
        ({"sort_by": "displayName"}, ["e", "f", "é"]),
        ({"filter": 'displayName lt "f"'}, ["e"]),
    ],
)
def test_the_database_orders_strings_by_code_point(
    sync_storage_factory, session, database_url, user_type, parameters, expected
):
    """The order of scim2-models holds whatever the collation of the column."""
    if database_url.startswith("sqlite"):
        pytest.skip("SQLite orders strings by code point")
    session.execute(text(LINGUISTIC_COLLATIONS[session.connection().dialect.name]))
    storage = sync_storage_factory()
    for name in ("é", "f", "e"):
        storage.create(user_type, UserModel(user_name=name, display_name=name))

    assert user_names(storage, user_type, **parameters) == expected


class WrappedUuid(TypeDecorator[uuid.UUID]):
    """A UUID column type of an application."""

    impl = Uuid
    cache_ok = True


@pytest.mark.parametrize(
    "uuid_type",
    [Uuid(), Uuid(native_uuid=False), WrappedUuid()],
    ids=["native when the database has one", "never native", "decorated"],
)
def test_a_uuid_is_compared_in_its_form_with_hyphens(session, uuid_type):
    """The database writes a UUID as its 32 digits, or with hyphens, depending on its type."""
    value = uuid.UUID("2819c223-7f76-453a-919d-413861904646")

    assert session.scalar(select(_UuidText(literal(value, uuid_type)))) == str(value)


def test_a_uuid_stored_as_a_string_variant_keeps_its_text(session):
    """A UUID column stored as a string on SQLite already holds its hyphens."""
    value = "2819c223-7f76-453a-919d-413861904646"
    uuid_type = Uuid(as_uuid=False).with_variant(String(36), "sqlite")

    assert session.scalar(select(_UuidText(literal(value, uuid_type)))) == value
