Changelog
=========

[0.6.0] - 2026-11-30
--------------------

Added
^^^^^
- :func:`~scim2_sqlalchemy.comparison_key` gives the expression of a unique column for an
  attribute that ignores the case, such as ``userName``.
- The storage warns with :exc:`~scim2_sqlalchemy.UniqueConstraintWarning` about a unique attribute
  that no unique constraint covers.
- A 409 tells the attribute, but never the value.

Changed
^^^^^^^
- The database checks the unique values, so two concurrent writes cannot take the same value.
  Give each unique attribute a unique constraint. Values and identifiers are no longer checked
  across resource types.
- :func:`~scim2_sqlalchemy.generate_mappings` gives a unique constraint to each unique attribute.
- :meth:`~scim2_sqlalchemy.SqlAlchemyStorage.generate_id` can run for a resource that the
  database then refuses.
- scim2-server 0.11.0 or later is required.

[0.5.0] - 2026-11-28
--------------------

Added
^^^^^
- The storage checks the uniqueness of sub-attributes, such as ``emails.value``. Each value
  of a multi-valued attribute counts on its own.
- Override :meth:`~scim2_sqlalchemy.SqlAlchemyStorage.generate_id` to choose the identifier of
  a new resource. The asynchronous storage awaits it, so the identifier can come from another
  service.

Changed
^^^^^^^
- scim2-server 0.10.0 or later is required.
- A mapping, and :func:`~scim2_sqlalchemy.generate_mappings`, refuse a unique attribute that
  clients never read back, with a :class:`ValueError`. A 409 would tell that another resource
  holds the value.

Fixed
^^^^^
- Per :rfc:`7643` erratum 8279, a unique value is checked against every resource type whose
  schema holds the attribute, not only the resource type being written.
- An update that keeps or swaps the values of a :class:`~scim2_sqlalchemy.Many` no longer gets
  a 409 from a unique index that the application adds to its table.

[0.4.0] - 2026-11-27
--------------------

Added
^^^^^
- :class:`~scim2_sqlalchemy.Entry` stores a multi-valued attribute holding one entry at most, such
  as a work email, in columns of the resource record.
- ``meta.created`` and ``meta.lastModified`` are optional: without them, the resources have no such
  date.
- The ``version`` of a :class:`~scim2_sqlalchemy.ResourceMapping` is optional. Without it,
  ``meta.version`` is a hash of the resource, keyed with the new ``version_key`` of the storages.

Changed
^^^^^^^
- Needs scim2-server 0.9.0 or later.
- The storages are built on the mapping core of scim2-server, :mod:`scim2_server.mapping`, which
  scim2-django shares. Some error and warning messages of the mappings change.
- :meth:`~scim2_sqlalchemy.ResourceMapping.schemas` publishes an attribute that is never returned
  with the mutability of its schema, rather than ``writeOnly``. A hidden sub-attribute of an
  immutable attribute keeps its own mutability.
- A :class:`~scim2_sqlalchemy.Link` refuses a relationship to another class than the record of
  the mapping it links to.

[0.3.0] - 2026-11-26
--------------------

Added
^^^^^
- :meth:`~scim2_sqlalchemy.ResourceMapping.schemas` marks as ``required`` an attribute whose column
  cannot be ``NULL`` and has no default.

Changed
^^^^^^^
- scim2-server 0.8.9 and scim2-models 0.12.7 or later are required.
- The storage returns the values that clients never read back, write-only or never returned, in
  the form their column holds, such as a hash. It does not write again a value equal to the stored
  one. A PATCH that removes such a value, or a PUT that sets it to ``null``, clears it.
- :class:`~scim2_sqlalchemy.Attribute` no longer takes ``readable``: make the attribute
  ``writeOnly`` in the schema.
- A mapping that worked in 0.2.0 can now raise a :class:`ValueError` for an attribute that clients
  could neither read nor write, an ``immutable`` attribute on a :class:`~scim2_sqlalchemy.Hashed`
  column, a :class:`~scim2_sqlalchemy.Many` holding values the schema never returns, or a
  :class:`~scim2_sqlalchemy.Link` whose removal would write ``NULL`` in a foreign key that refuses
  it.
- A mapping warns about a column that needs a value the storage never writes.
- :func:`~scim2_sqlalchemy.generate_mappings` stores no value of a multi-valued attribute that the
  schema never returns.

Fixed
^^^^^
- An attribute that clients never read back, or a complex attribute none of whose sub-attributes
  is returned, is published with ``returned`` ``never``, as ``writeOnly`` unless it is
  ``immutable``, and never as ``required``.
- The storage neither filters, sorts, nor checks the uniqueness of a value that clients never read
  back, and a link never displays it.
- An attribute on a :class:`~sqlalchemy.schema.Computed` column is read-only.
- A change that a foreign key of the database refuses gets a 409, rather than a 500 error.

[0.2.0] - 2026-11-24
--------------------

Added
^^^^^
- MariaDB 10.10 and later is supported. Strings compare by code point, as on PostgreSQL. The
  storage raises a :class:`ValueError` on MySQL and on older versions of MariaDB.

Changed
^^^^^^^
- scim2-server 0.8.8 or later is required.
  A cursor that holds a sort value now raises ``invalidCursor`` on a search without ``sortBy``.

- A mapping that worked in 0.1.2 can now raise a :class:`ValueError`:

  - a :class:`~scim2_sqlalchemy.Many` cannot hold write-only values, and its sub-attributes are
    either all written or all read-only, since writing the resource replaces the entries;
  - a string attribute is mapped to a column of strings or of bytes, or to a property casting
    another column, except for ``id``;
  - ``id`` is mapped to a column that cannot hold ``NULL``, or to a property.

- A :class:`~scim2_sqlalchemy.SqlAlchemyStorage` now raises a :class:`ValueError` when its provider
  declares a resource type that no mapping stores.

- :func:`~scim2_sqlalchemy.generate_mappings` gives no column to a write-only sub-attribute of a
  multi-valued attribute.

Fixed
^^^^^
- The read-only entries of a :class:`~scim2_sqlalchemy.Many` are no longer written.
- A new resource, or an entry, without a value that its column needs is refused with a 400 error,
  rather than a 500. A column needs a value when it cannot be ``NULL`` and has no default.
- A string attribute in a column of another type no longer fails on each read: the mapping refuses
  it.
- A filter on a UUID the database stores without hyphens, as SQLite does, such as
  ``id sw "2819c223-"``, compares it in its form with hyphens.
- An identifier too large for its integer column finds nothing, rather than raising a 500 error.
  In a filter, an integer too large for its column compares as a number beyond every stored value.
  A cursor holding an integer no database stores is an invalid cursor, and so is a cursor whose
  sort value does not fit the sort column, rather than raising a 500 error.
- A search at the root sorted on an attribute that the resource types store in different types is
  refused with a 400 error, rather than a 500.
- An update only checks the unique values it changes, so a resource sharing a value with another
  one, under the case rules of SCIM, remains writable.
- A new resource carrying the ``id`` of another resource gets a 409 for its unique values, rather
  than a 500 error.
- A value that a unique constraint of the database refuses gets a 409, rather than a 500 error,
  even when the storage finds no other resource holding it.
- On PostgreSQL, a filter on a boolean stored in a column of integers no longer raises a 500
  error.

[0.1.2] - 2026-11-19
--------------------

Fixed
^^^^^
- Per :rfc:`7643#section-2.1`, paths in a :class:`~scim2_sqlalchemy.ResourceMapping` are case
  insensitive. Two paths to the same attribute are refused, and so are an attribute and one of its
  sub-attributes.
- A single-valued attribute is refused when it is mapped to several
  :class:`~scim2_sqlalchemy.Link`.
- A storage refused for a missing mapping no longer leaves its mappings partly bound.

[0.1.1] - 2026-10-21
--------------------

Changed
^^^^^^^
- Requires scim2-server 0.8.1.

Fixed
^^^^^
- The package imports without the ``asyncio`` extra.

[0.1.0] - 2026-10-11
--------------------

Added
^^^^^
- Initial release: :class:`~scim2_sqlalchemy.SqlAlchemyStorage` and
  :class:`~scim2_sqlalchemy.AsyncSqlAlchemyStorage` serve SQLAlchemy models to
  :doc:`scim2-server <scim2_server:index>`. They filter, sort and page the resources in the
  database, with ``startIndex`` or with the cursors of :rfc:`9865`.
- :class:`~scim2_sqlalchemy.ResourceMapping` maps the resources to existing SQLAlchemy models.
  :func:`~scim2_sqlalchemy.generate_mappings` generates the tables and the mappings for a server
  without a database of its own.
