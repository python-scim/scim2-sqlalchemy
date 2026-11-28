Map a data model
================

This guide maps the SQLAlchemy models of an application to SCIM resources, case by case. It is
for developers who have followed the :doc:`../overview` and map a model that it does not cover:
an extension, a computed value, a custom resource type, or tables with other identifiers. It
does not cover the choice of the schemas the server publishes: for this choice, read
:doc:`publish-the-stored-attributes`.

The examples extend the intranet of the :doc:`../overview`.

Prepare the SQLAlchemy model
----------------------------

Give each SQLAlchemy model the columns the storage needs:

- a primary key, mapped to ``id``. A :class:`~scim2_sqlalchemy.ResourceMapping` without it
  raises a :class:`ValueError`;
- a creation date and a modification date, mapped to ``meta.created`` and
  ``meta.lastModified``. Without them, the resources have no such date;
- an integer :ref:`version counter <sqlalchemy:mapper_version_counter>`, declared as the
  ``version_id_col`` of the mapper, and passed as the ``version`` of the mapping. Without it,
  ``meta.version`` is a hash of the resource, keyed with the ``version_key`` of the storage.

The project model of the intranet has these columns:

.. literalinclude:: ../_examples/intranet/projects.py
   :language: python
   :pyobject: ProjectRecord

Per :rfc:`RFC 7643 §3.1 <7643#section-3.1>`, two resources never share an ``id``, even of
different types. A search at the root of the server returns the resources of every type
together, and clients tell them apart by their ``id``. The integers of an autoincrement column
start again in each table, so they break this rule as soon as the server serves two resource
types. Use a UUID, with the :class:`~sqlalchemy.types.Uuid` type, or a sequence that every
table shares.

The primary key may be an integer, a string or a UUID, and the storage returns it as a string.
Give its column a default, such as ``default=uuid.uuid4``, a server default, or an
autoincrement, so that the database fills the key of each new resource.

Map a column
------------

Map an attribute to a column of the model. Map a complex attribute holding a single value, such
as ``name``, by its sub-attributes:

.. code-block:: python

   {
       "userName": Account.login,
       "name.givenName": Account.first_name,
       "name.familyName": Account.last_name,
   }

A path to a complex attribute alone, such as ``name``, raises a :class:`ValueError`. Leave out
the attributes the model has no column for: the storage refuses a value for them. To keep
clients from sending such values, read :doc:`publish-the-stored-attributes`.

A new resource needs a value for each column that cannot be ``NULL`` and has no default. The
storage refuses a resource without this value with a 400 error. It also refuses an entry of a
:class:`~scim2_sqlalchemy.Many` without this value. The storage does not see the values the application sets
itself, such as in the constructor of the model or in a ``before_insert`` event. Declare such a
value as the ``default`` or the ``server_default`` of the column.

The mapping warns about a column of the record that needs a value but that the storage never
writes, such as a column left out of the mapping or mapped as read-only. Creating a resource
would then fail in the database. The setter of a property is taken to write the columns that
its expression reads.

Declare the unique constraints
------------------------------

The database checks the attributes that the schema makes unique, such as ``userName``. Give each
of them a unique constraint in the model:

- a ``caseExact`` attribute: ``unique=True`` on its column, or a
  :class:`~sqlalchemy.schema.UniqueConstraint` or a unique :class:`~sqlalchemy.schema.Index` on
  this column alone;
- an attribute that ignores the case: a second column, computed with
  :func:`~scim2_sqlalchemy.comparison_key`, and ``unique=True``;
- a unique value of a :class:`~scim2_sqlalchemy.Many`: the same, on the column of the entries;
- a unique :class:`~scim2_sqlalchemy.Link`: ``unique=True`` on the foreign key that links to the
  other record, in the association table or in the record.

The ``code`` of a project ignores the case, so the project model computes ``code_key`` from it:

.. literalinclude:: ../_examples/intranet/projects.py
   :language: python
   :start-at: code: Mapped[str]
   :end-before: title: Mapped

On MariaDB, give a ``caseExact`` column a binary collation, such as ``utf8mb4_nopad_bin``. The
default collations ignore the case, so their unique constraint refuses ``babs`` next to ``Babs``.

The storage warns with a :exc:`~scim2_sqlalchemy.UniqueConstraintWarning` about a unique
attribute that no constraint of the model covers. It does not see an index that a migration
creates outside the models. In that case, filter the warning for this attribute:

.. code-block:: python

   import warnings
   from scim2_sqlalchemy import UniqueConstraintWarning

   warnings.filterwarnings(
       "ignore", message=".*:Project:code,", category=UniqueConstraintWarning
   )

For what each database compares, read :doc:`../explanation`.

Map an extension
----------------

Map the attribute of an extension by its full path, the URN of the schema then the attribute
name. The mapping takes the model with its extensions, such as ``User[Workplace]``:

.. literalinclude:: ../_examples/intranet/projects.py
   :language: python
   :start-at: class Workplace
   :end-before: project_members =

Map a computed value
--------------------

Map an attribute to a :class:`~sqlalchemy.ext.hybrid.hybrid_property` when the model computes
its value. The storage reads the property, and filters and sorts with its expression. Without a
setter, the attribute is read-only: the storage never writes it, and refuses a different value
with a 400 error. The ``displayName`` of the intranet joins the first and the last name:

.. literalinclude:: ../_examples/intranet/models.py
   :language: python
   :start-at: @hybrid_property
   :end-before: @hybrid_property
   :dedent: 4

Convert a value
---------------

Map an attribute to a :class:`~sqlalchemy.ext.hybrid.hybrid_property` with a setter and an
expression when the column holds the value in another form. The getter and the setter convert
the value in Python. The expression converts it in SQL, so that filters and sorts compare SCIM
values. The following model stores ``active`` in a ``status`` column, which holds ``enabled``
or ``disabled``:

.. code-block:: python

   class Account(Base):
       status: Mapped[str | None]

       @hybrid_property
       def active(self):
           return None if self.status is None else self.status == "enabled"

       @active.inplace.setter
       def _active_setter(self, value):
           self.status = None if value is None else ("enabled" if value else "disabled")

       @active.inplace.expression
       @classmethod
       def _active_expression(cls):
           return cls.status == "enabled"

Map the attribute to the property, with ``"active": Account.active``. The filter
``active eq true`` then returns the accounts whose status is ``enabled``.

Keep the expression ``NULL`` when the column is ``NULL``, as ``status == "enabled"`` does. The
filter ``active pr`` then holds only for the accounts with a status. A request removing the
attribute passes :data:`None` to the setter.

A string attribute is read from a column of strings, or of bytes, which the storage encodes in
base64. The mapping refuses a string attribute in a column of another type, such as an integer,
except for ``id``. Convert such a column with a property, whose expression casts it to a string.

Map an enumerated column
------------------------

Map a string attribute to a column of type :class:`~sqlalchemy.types.Enum` directly, without a
property. The attribute holds the string the column stores: the name of the member, or its value
when the column has ``values_callable``. Take this enumeration:

.. code-block:: python

   class Color(enum.Enum):
       Red = "Crimson"
       blue = "azure"

A column ``Enum(Color)`` gives the strings ``Red`` and ``blue``. With
``values_callable=lambda members: [member.value for member in members]``, it gives ``Crimson``
and ``azure``.

Filters and sorts compare these strings, as on any string column, and not the order of the
members. This also holds for the native enumerations of PostgreSQL. The storage refuses a string
outside the enumeration with a 400 error.

Map a write-only or a read-only attribute
-----------------------------------------

Wrap a column or a property in an :class:`~scim2_sqlalchemy.Attribute` with ``writable=False``
to make its attribute read-only, even when the column or the property can be written. A property
without setter, or a :class:`~sqlalchemy.schema.Computed` column, is read-only without it.

An attribute that the schema makes ``writeOnly``, such as ``password``, or never returns, holds a
value that clients never read back. The storage still reads it, in the form its column holds,
such as a hash, and the server never shows it to clients. A PUT without the value gives the
stored one back to the storage, which keeps it as it is: a value equal to the stored one is not
written again. A PATCH that removes the value, or a PUT that sets it to ``null``, clears it. The
storage neither filters nor sorts on such a value. The schema cannot make it unique: the mapping
refuses it, as a 409 would tell that another resource holds the value.

The intranet hashes the password in the setter of a property, whose getter returns the hash:

.. literalinclude:: ../_examples/intranet/models.py
   :language: python
   :start-at: def password(self)
   :end-before: class EmailAddress
   :dedent: 4
   :prepend: @hybrid_property

The schema makes ``password`` write-only, so the mapping is plain:

.. code-block:: python

   {"password": Account.password}

A column of type :class:`~scim2_sqlalchemy.Hashed` hashes the values the same way, without a
property: ``mapped_column(Hashed(hash_password))``. The mapping refuses it for an attribute that
clients read, since they would read the hash. It also refuses it for an ``immutable`` attribute:
a client sending the value again would get a 400 error, since the value never matches its hash.

When a setter turns ``None`` into a value, such as a hash that matches no password, the getter
should give ``None`` back for this value. Otherwise, a removed password still reads as a value.

A write-only sub-attribute of an ``immutable`` attribute can change, as the schema makes it
write-only.

The mapping refuses an attribute that clients could neither read nor write, such as a
write-only attribute on a property without setter, or on a computed column.

Map a list of values
--------------------

Map a multi-valued attribute holding plain values, such as a list of strings, with
:class:`~scim2_sqlalchemy.Many`. Give it the :func:`~sqlalchemy.orm.relationship` to the child
model, and the column holding the values. The projects of the intranet have tags, one per row of
a child table:

.. literalinclude:: ../_examples/intranet/projects.py
   :language: python
   :start-at: class ProjectTag
   :end-before: class UserReference

.. code-block:: python

   {"tags": Many(ProjectRecord.tags, ProjectTag.name)}

Declare the relationship with ``cascade="all, delete-orphan"``: writing the resource replaces
its values, and the :ref:`delete-orphan <sqlalchemy:cascade_delete_orphan>` cascade deletes the
former ones. A relationship without this cascade raises a :class:`ValueError`. The ``order_by``
of the relationship gives the order of the values, and the storage keeps their duplicates.

A filter such as ``tags eq "moon"`` holds when one value matches, and ``tags[value eq "moon"]``
selects the same projects. A sort on the attribute uses the first value.

A multi-valued sub-attribute of a complex attribute cannot be mapped, and raises a
:class:`ValueError`.

Map entries of a child table
----------------------------

Map a multi-valued complex attribute whose entries belong to the resource, such as ``emails``,
with :class:`~scim2_sqlalchemy.Many` too. Give it the relationship to the child model, and the
column of each sub-attribute:

.. code-block:: python

   {
       "emails": Many(
           Account.emails,
           {
               "value": EmailAddress.address,
               "type": EmailAddress.kind,
               "primary": EmailAddress.preferred,
           },
       )
   }

The relationship needs the same cascade as for a list of values, and its ``order_by`` gives the
order of the entries. A sort on the attribute uses the entry marked ``primary``, or else the
first entry.

Writing the resource creates its entries again, so the mapping refuses a sub-attribute that
clients never read back, such as a write-only one. Its value comes back in the form its column
holds, such as a hash, and would be written again in a new entry. The mapping also refuses a
read-only sub-attribute next to written ones: the sub-attributes are all written or all
read-only.

Link to other resources
-----------------------

Map a complex attribute whose value is another resource with
:class:`~scim2_sqlalchemy.Link`. Give it the relationship, and the name of the resource
type of the linked resources:

- for a multi-valued attribute, such as the ``members`` of a group, give a relationship holding
  several records;
- for a single-valued attribute, such as the ``manager`` of an enterprise user or the ``owner``
  of a project, give a relationship holding one record, such as a many-to-one relationship.

.. code-block:: python

   {
       "owner": Link(ProjectRecord.owner, "User"),
       "members": Link(ProjectRecord.members, "User"),
   }

A relationship that does not hold as many records as the attribute raises a :class:`ValueError`.
A client can remove a single link, so the foreign key of a many-to-one relationship must accept
``NULL``. The mapping raises a :class:`ValueError` otherwise, unless the schema makes the
attribute required, and the extension holding it too. Removing a link of a one-to-many
relationship writes ``NULL`` in the foreign key of the linked record, so this foreign key must
accept ``NULL`` too.
The storage reads ``value`` from the identifier of the linked resource, and the display name,
``display`` or ``displayName``, from its ``displayName``, or else its ``userName``. With a provider, it also gives each entry a
``$ref``. Writing the resource changes the links: a link to an unknown resource, or an entry
without ``value``, raises a 400 error. The linked resources are never created or deleted.

A storage serves the resource type of every :class:`~scim2_sqlalchemy.Link`. It raises a
:class:`ValueError` otherwise.

Link to several resource types
------------------------------

Map an attribute whose entries are resources of several types, such as the ``members`` of a
group holding users and groups, to a list of :class:`~scim2_sqlalchemy.Link`, one per resource
type:

.. code-block:: python

   {
       "members": [
           Link(Team.members, "User", type="User"),
           Link(Team.subteams, "Group", type="Group"),
       ],
   }

The storage reads the entries of each Link in the order of the list. For a single-valued
attribute, it reads the first Link holding a record. It writes each entry in the Link holding
the resource of its ``value``: per :rfc:`RFC 7643 §3.1 <7643#section-3.1>`, two resources never
share an ``id``. The storage reads the direct members only, so a group may hold itself.

Give each Link a ``type`` to fill the ``type`` sub-attribute of its entries. A client may send
``type``: the storage compares it as filters compare strings, and refuses a type other than the
one of the Link with a 400 error. Filters such as ``members[type eq "Group"]`` compare it too.
Give a ``type`` to every Link of an attribute, or to none: without it, the storage does not
store the ``type`` sub-attribute.

A Link to one resource type takes a ``type`` too. ``Link(Account.teams, "Group",
type="direct")`` gives the groups of a user the type ``direct``.

Map a custom resource type
--------------------------

Map a resource type of the application the same way as a standard one. Declare its SCIM model
first: for the steps, read :doc:`scim2_models:how-to/define-custom-models`. The intranet serves
its projects, whose owner and members are users, and which have tags:

.. literalinclude:: ../_examples/intranet/projects.py
   :language: python
   :start-at: class UserReference
   :end-before: PROJECTS =

Map it to the project model:

.. literalinclude:: ../_examples/intranet/projects.py
   :language: python
   :start-at: PROJECTS =
   :end-before: def create_provider

Serve it next to the users. The mappings of the storage are keyed by the name of each resource
type:

.. literalinclude:: ../_examples/intranet/projects.py
   :language: python
   :pyobject: create_storage

Create a project owned by a user:

.. doctest::

   >>> from scim2_server.applications.wsgi import WSGIApplication
   >>> from sqlalchemy import create_engine
   >>> from sqlalchemy.orm import Session
   >>> from werkzeug.test import Client
   >>> from intranet.models import Base
   >>> from intranet.projects import create_provider
   >>> from intranet.projects import create_storage

   >>> engine = create_engine("sqlite://")
   >>> Base.metadata.create_all(engine)
   >>> session = Session(engine)
   >>> provider = create_provider()
   >>> client = Client(WSGIApplication(create_storage(session, provider), provider))
   >>> user = client.post("/v2/Users", json={"userName": "bjensen"}).json
   >>> project = client.post(
   ...     "/v2/Projects",
   ...     json={"code": "APOLLO", "owner": {"value": user["id"]}, "tags": ["moon"]},
   ... ).json
   >>> project["owner"]
   {'value': '...', '$ref': 'http://localhost/v2/Users/...', 'display': 'bjensen'}
   >>> project["tags"]
   ['moon']
   >>> session.close()
   >>> engine.dispose()

For every parameter of the mapping and of the storage, read :doc:`../reference/mapping` and
:doc:`../reference/storages`.
