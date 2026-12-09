""" """

import copy
import ctypes
import json
import logging
from collections.abc import Callable, Iterator
from typing import Any, ClassVar, NoReturn, cast

from samtranslator.parser.parser import Parser
from samtranslator.third_party.py27hash.hash import Hash

LOG = logging.getLogger(__name__)
# Constants based on Python2.7 dictionary
# See: https://github.com/python/cpython/blob/v2.7.18/Objects/dictobject.c
MINSIZE = 8
PERTURB_SHIFT = 5

unicode_string_type = str  # TODO: remove it, python 2 legacy code
long_int_type = int  # TODO: remove it, python 2 legacy code


def to_py27_compatible_template(  # noqa: PLR0912
    template: dict[str, Any], parameter_values: dict[str, Any] | None = None
) -> None:
    """
    Convert an input template to a py27hash-compatible template. This function has to be run before any
    manipulation occurs for sake of keeping the same initial state. This function modifies the input template,
    rather than return a copied template. We choose not to return a copy because copying the template might
    change its internal state in Py2.7.
    We only convert necessary parts in the template which could affect the hash generation for Serverless Api
    template is modified
    Also update parameter_values to py27hash-compatible if it is provided.

    Parameters
    ----------
    template: dict
        input template
    """
    # Passing to parser for a simple validation. Validation is normally done within translator.translate(...).
    # However, becuase this conversion is done before translate and also requires the template to be valid, we
    # perform a simple validation here to just make sure the template is minimally safe for conversion.
    Parser.validate_datatypes(template)  # type: ignore[no-untyped-call]

    if not _template_has_api_resource(template) and not _template_has_httpapi_resource_with_default_authorizer(  # type: ignore[no-untyped-call, no-untyped-call]
        template
    ):
        # no need to convert when all of the following conditions are true:
        # 1. template does not contain any API resource
        # 2. template does not contain any HttpApi resource with DefaultAuthorizer (TODO: remove after py3 migration and fix of security issue)
        return

    if "Globals" in template and isinstance(template["Globals"], dict) and "Api" in template["Globals"]:
        # "Api" section under "Globals" could affect swagger generation for AWS::Serverless::Api resources
        template["Globals"]["Api"] = _convert_to_py27_type(template["Globals"]["Api"])  # type: ignore[no-untyped-call]

    if "Parameters" in template and isinstance(template["Parameters"], dict):
        new_parameters_dict = Py27Dict()
        for logical_id, param_dict in template["Parameters"].items():
            if isinstance(param_dict, dict) and "Default" in param_dict:
                param_dict["Default"] = _convert_to_py27_type(param_dict["Default"])  # type: ignore[no-untyped-call]

            # dict keys have to be Py27UniStr for correct serialization
            new_parameters_dict[Py27UniStr(logical_id)] = param_dict
        template["Parameters"] = new_parameters_dict

    if "Resources" in template and isinstance(template["Resources"], dict):
        new_resources_dict = Py27Dict()
        for logical_id, resource_dict in template["Resources"].items():
            if isinstance(resource_dict, dict):
                resource_type = resource_dict.get("Type")
                resource_properties = resource_dict.get("Properties")
                if resource_properties is not None:
                    # We only convert for AWS::Serverless::Api resource
                    if resource_type in [
                        "AWS::Serverless::Api",
                        "AWS::Serverless::HttpApi",
                    ]:
                        resource_dict["Properties"] = _convert_to_py27_type(resource_properties)  # type: ignore[no-untyped-call]
                    elif resource_type in ["AWS::Serverless::Function", "AWS::Serverless::StateMachine"]:
                        # properties below could affect swagger generation
                        if "Condition" in resource_dict:
                            resource_dict["Condition"] = _convert_to_py27_type(resource_dict["Condition"])  # type: ignore[no-untyped-call]
                        if "FunctionName" in resource_properties:
                            resource_properties["FunctionName"] = _convert_to_py27_type(  # type: ignore[no-untyped-call]
                                resource_properties["FunctionName"]
                            )
                        if "Events" in resource_properties:
                            resource_properties["Events"] = _convert_to_py27_type(resource_properties["Events"])  # type: ignore[no-untyped-call]

            new_resources_dict[Py27UniStr(logical_id)] = resource_dict
        template["Resources"] = new_resources_dict

    if parameter_values:
        for key, val in parameter_values.items():
            parameter_values[key] = _convert_to_py27_type(val)  # type: ignore[no-untyped-call]


def undo_mark_unicode_str_in_template(template_dict: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(json.dumps(template_dict)))


class Py27UniStr(unicode_string_type):
    """
    A string subclass to allow string be recognized as Python2 unicode string
    To preserve the instance type in string operations, we need to override certain methods
    """

    def __add__(self, other):  # type: ignore[no-untyped-def]
        return Py27UniStr(super().__add__(other))

    def __repr__(self) -> str:
        return "u" + super().encode("unicode_escape").decode("ascii").__repr__().replace("\\\\", "\\")

    def upper(self) -> "Py27UniStr":
        return Py27UniStr(super().upper())

    def lower(self) -> "Py27UniStr":
        return Py27UniStr(super().lower())

    def replace(self, __old, __new, __count=None):  # type: ignore[no-untyped-def]
        if __count:
            return Py27UniStr(super().replace(__old, __new, __count))
        return Py27UniStr(super().replace(__old, __new))

    def split(self, sep=None, maxsplit=-1):  # type: ignore[no-untyped-def]
        return [Py27UniStr(s) for s in super().split(sep, maxsplit)]

    def __deepcopy__(self, memo):  # type: ignore[no-untyped-def]
        return self  # strings are immutable

    def _get_py27_hash(self) -> int:
        h: int | None = getattr(self, "_py27_hash", None)
        if h is None:
            self._py27_hash = h = ctypes.c_size_t(Hash.hash(self)).value
        return h


class Py27LongInt(long_int_type):
    """
    An int subclass to allow int be recognized as Python2 long int
    Overriding __repr__ only
    """

    PY2_MAX_INT = 9223372036854775807  # sys.maxint from Python2.7 Lambda runtime

    def __repr__(self) -> str:
        if self > Py27LongInt.PY2_MAX_INT:
            return super().__repr__() + "L"
        return super().__repr__()

    def __deepcopy__(self, memo):  # type: ignore[no-untyped-def]
        return self  # primitive types (ints) are immutable


# Leaf types that `copy.deepcopy` returns unchanged (by `copy._deepcopy_atomic`, or by their own
# `__deepcopy__` for the Py27 types). Matched by exact type.
_DEEPCOPY_RETURNS_SAME = frozenset([str, Py27UniStr, int, bool, float, type(None), Py27LongInt])


def _free_slot(order: dict[int, Any], h: int, mask: int) -> int:
    """`Py27Keys._get_key_idx` of a key with hash `h` that is not in a table with no DUMMY slots."""
    i = h & mask
    walker, perturb = i, h
    while i in order:
        walker = (walker << 2) + walker + perturb + 1
        i = walker & mask
        perturb >>= PERTURB_SHIFT
    return i


class Py27Keys:  # noqa: PLW1641
    """
    A class for tracking keys based on based on Python 2.7 order.
    Based on https://github.com/python/cpython/blob/v2.7.18/Objects/dictobject.c.

    The order of keys in Python 2.7 is path dependent -- the order of inserts and deletes matters
    in determining the iteration order.

    `_readd_is_same` caches what `__deepcopy__` found out about this table. Every write to keyorder,
    size, fill or mask must reset it to None (add, remove and _resize do).
    """

    # marker for deleted keys
    # we use DUMMY for a dummy key, force it to be treated as a str to avoid mypy unhappy
    DUMMY: str = cast(str, ["dummy"])
    _LARGE_DICT_SIZE_THRESHOLD = 50000

    def __init__(self) -> None:
        super().__init__()
        self.debug = False
        self.keyorder: dict[int, str] = {}
        self.size = 0  # current size of the keys, equivalent to ma_used in dictobject.c
        self.fill = 0  # increment count when a key is added, equivalent to ma_fill in dictobject.c
        self.mask = MINSIZE - 1  # Python2 default dict size
        # Whether __deepcopy__'s re-add gives this very table back (None: not known yet). Every
        # change to the table resets it.
        self._readd_is_same: bool | None = None

    def __deepcopy__(self, memo):  # type: ignore[no-untyped-def]
        # add keys in the py2 order -- we can't do a straigh-up deep copy of keyorder because
        # in py2 copy.deepcopy of a dict may result in reordering of the keys
        if self._readd_is_same:
            # Found on an earlier copy, and nothing has changed since: copy the table instead.
            ret = Py27Keys()
            ret.keyorder, ret.size, ret.fill, ret.mask = dict(self.keyorder), self.size, self.fill, self.mask
            ret._readd_is_same = True
            return ret
        ret = Py27Keys()
        keys = self.keys()
        if all(type(k) in _DEEPCOPY_RETURNS_SAME for k in keys):
            ret._add_all(keys)  # copy.deepcopy(k, memo) is k
        else:
            for k in keys:
                ret.add(copy.deepcopy(k, memo))  # type: ignore[no-untyped-call]
        # The same table means slot for slot (keys and dummies), with the same size, fill and mask,
        # and only keys that copy.deepcopy returns as they are: then every later add, remove, copy
        # and deepcopy behaves the same on both.
        same = ret.keyorder == self.keyorder and (ret.size, ret.fill, ret.mask) == (self.size, self.fill, self.mask)
        self._readd_is_same = same and all(type(k) in _DEEPCOPY_RETURNS_SAME for k in ret.keyorder.values())
        if self._readd_is_same:
            ret._readd_is_same = True
        return ret

    def _add_all(self, keys: list[Any]) -> None:
        """
        `add(k)` for each of `keys`, in order, on this new, empty table, in one loop: the same slots,
        size, fill and mask. The keys come from one table, so no two are equal, and a new table has no
        DUMMY slots, so each key takes the first free slot on its probe path and fill always equals size.
        """
        mask = self.mask
        order: dict[int, Any] = {}
        hashes: dict[int, int] = {}  # by slot
        for k in keys:
            h = k._get_py27_hash() if isinstance(k, Py27UniStr) else ctypes.c_size_t(Hash.hash(k)).value
            i = _free_slot(order, h, mask)
            order[i] = k
            hashes[i] = h
            size = len(order)
            if size * 3 >= (mask + 1) * 2:  # _resize
                request = size * (2 if size > self._LARGE_DICT_SIZE_THRESHOLD else 4)
                newsize = MINSIZE
                while newsize <= request:
                    newsize <<= 1
                mask = newsize - 1
                old, old_hashes = order, hashes
                order, hashes = {}, {}
                for j in sorted(old):
                    h = old_hashes[j]
                    i = _free_slot(order, h, mask)
                    order[i] = old[j]
                    hashes[i] = h
        self.keyorder = order
        self.size = self.fill = len(order)
        self.mask = mask
        self._readd_is_same = None

    def _get_key_idx(self, k):  # type: ignore[no-untyped-def]
        """Gets insert location for k"""

        # Py27UniStr caches the hash to improve performance so use its method instead of always computing the hash
        h = k._get_py27_hash() if isinstance(k, Py27UniStr) else ctypes.c_size_t(Hash.hash(k)).value
        i = h & self.mask

        if i not in self.keyorder or self.keyorder[i] == k:
            # empty slot or keys match
            return i

        freeslot = None
        if i in self.keyorder and self.keyorder[i] is self.DUMMY:
            # dummy slot
            freeslot = i

        walker = i
        perturb = h
        while i in self.keyorder and self.keyorder[i] != k:
            walker = (walker << 2) + walker + perturb + 1
            i = walker & self.mask

            if i not in self.keyorder:
                return i if freeslot is None else freeslot
            if self.keyorder[i] == k:
                return i
            if freeslot is None and self.keyorder[i] is self.DUMMY:
                freeslot = i
            perturb >>= PERTURB_SHIFT
        return i

    def _resize(self, request):  # type: ignore[no-untyped-def]
        """
        Resizes allocated size based
        """
        newsize = MINSIZE
        while newsize <= request:
            newsize <<= 1

        self._readd_is_same = None
        self.mask = newsize - 1

        # Reset key list to simulate the dict resize and copy operation
        oldkeyorder = copy.copy(self.keyorder)
        self.keyorder = {}
        self.fill = self.size = 0
        # reinsert all the keys using original order
        for idx in sorted(oldkeyorder.keys()):
            if oldkeyorder[idx] is not self.DUMMY:
                self.add(oldkeyorder[idx])  # type: ignore[no-untyped-call]

    def remove(self, key):  # type: ignore[no-untyped-def]
        """Removes key"""
        i = self._get_key_idx(key)  # type: ignore[no-untyped-call]
        if i in self.keyorder and self.keyorder[i] is not self.DUMMY:
            self._readd_is_same = None
            self.keyorder[i] = self.DUMMY
            self.size -= 1

    def add(self, key):  # type: ignore[no-untyped-def]
        """Adds key"""
        start_size = self.size
        i = self._get_key_idx(key)  # type: ignore[no-untyped-call]
        if i not in self.keyorder:
            # We are not replacing an existing key or a DUMMY key, increment fill
            self._readd_is_same = None
            self.size += 1
            self.fill += 1
            self.keyorder[i] = key
        else:
            if self.keyorder[i] is self.DUMMY:
                self.size += 1
            if self.keyorder[i] != key:
                self._readd_is_same = None
                self.keyorder[i] = key

        # Resize if 2/3 capacity
        if self.size > start_size and self.fill * 3 >= ((self.mask + 1) * 2):
            # Python2 dict increases size by a factor of 4 for small dict, and 2 for large dict
            self._resize(self.size * (2 if self.size > self._LARGE_DICT_SIZE_THRESHOLD else 4))  # type: ignore[no-untyped-call]

    def keys(self) -> list[str]:
        """Return keys in Python2 order"""
        return [self.keyorder[key] for key in sorted(self.keyorder.keys()) if self.keyorder[key] is not self.DUMMY]

    def __setstate__(self, state):  # type: ignore[no-untyped-def]
        """
        Overrides default pickling object to force re-adding all keys and match Python 2.7 deserialization logic.

        :param state: input state
        """
        self.__dict__ = state
        keys = self.keys()

        # Clear keys and re-add to match deserialization logic
        self.__init__()  # type: ignore[misc]

        for k in keys:
            if k == self.DUMMY:
                continue
            self.add(k)  # type: ignore[no-untyped-call]

    def __iter__(self) -> Iterator[str]:
        """
        Default iterator
        """
        return iter(self.keys())

    def __eq__(self, other):  # type: ignore[no-untyped-def]
        if isinstance(other, Py27Keys):
            return self.keys() == other.keys()
        if isinstance(other, list):
            return self.keys() == other
        return False

    def __len__(self) -> int:
        return len(self.keys())

    def merge(self, other):  # type: ignore[no-untyped-def]
        """
        Merge keys from an exisitng iterable into this key list.
        Equivalent to PyDict_Merge

        :param other: iterable
        """
        if len(other) == 0 or self is other:
            # nothing to do
            return

        # PyDict_Merge initial merge size is double the size of current + incoming dict
        if ((self.fill + len(other)) * 3) >= ((self.mask + 1) * 2):
            self._resize((self.size + len(other)) * 2)  # type: ignore[no-untyped-call]

        # Copy actual keys
        for k in other:
            self.add(k)  # type: ignore[no-untyped-call]

    def copy(self) -> "Py27Keys":
        """
        Makes a copy of self
        """
        # Copy creates a new object and merges keys in
        new = Py27Keys()
        new.merge(self.keys())  # type: ignore[no-untyped-call, no-untyped-call]
        return new

    def pop(self):  # type: ignore[no-untyped-def]
        """
        Pops the top element from the sorted keys if it exists. Returns None otherwise.
        """
        if self.keyorder:
            value = self.keys()[0]
            self.remove(value)  # type: ignore[no-untyped-call]
            return value
        return None


class Py27Dict(dict):  # type: ignore[type-arg]
    """
    Compatibility class to support Python2.7 style iteration in Python3.x
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """
        Overrides dict logic to always call set item. This allows Python2.7 style iteration
        """
        super().__init__()

        # Initialize iteration key list
        self.keylist = Py27Keys()

        # Initialize base arguments
        self.update(*args, **kwargs)  # type: ignore[no-untyped-call]

    def __deepcopy__(self, memo):  # type: ignore[no-untyped-def]
        cls = self.__class__
        result = cls.__new__(cls)
        for k, v in self.__dict__.items():
            setattr(result, k, copy.deepcopy(v, memo))

        for key, value in super().items():
            super(Py27Dict, result).__setitem__(copy.deepcopy(key, memo), copy.deepcopy(value, memo))

        return result

    def __reduce__(self):  # type: ignore[no-untyped-def]
        """
        Method necessary to fully pickle Python 3 subclassed dict objects with attribute fields.
        """
        return super().__reduce__()

    def __setitem__(self, key, value):  # type: ignore[no-untyped-def]
        """
        Override of __setitem__ to track keys and simulate Python2.7 dict

        Parameters
        ----------
        key: hashable
        value: Any
        """
        super().__setitem__(key, value)
        self.keylist.add(key)  # type: ignore[no-untyped-call]

    def __delitem__(self, key):  # type: ignore[no-untyped-def]
        """
        Override of __delitem__ to track kyes and simulate Python2.7 dict.

        Parameters
        ----------
        key: hashable
        """
        super().__delitem__(key)
        self.keylist.remove(key)  # type: ignore[no-untyped-call]

    def update(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        """
        Overrides dict logic to always call set item. This allows Python2.7 style iteration.

        Parameters
        ----------
        args: args
        kwargs: keyword args
        """
        for arg in args:
            # Cast to dict if applicable. Otherwise, assume it's an iterable of (key, value) pairs
            _arg = arg
            if isinstance(arg, dict):
                # Merge incoming keys into keylist
                self.keylist.merge(arg.keys())  # type: ignore[no-untyped-call]
                _arg = arg.items()

            for k, v in _arg:
                self[k] = v

        for k, v in dict(**kwargs).items():
            self[k] = v

    def clear(self) -> None:
        """
        Clears the dict along with its backing Python2.7 keylist.
        """
        super().clear()
        self.keylist = Py27Keys()

    def copy(self) -> "Py27Dict":
        """
        Copies the dict along with its backing Python2.7 keylist.

        Returns
        -------
        Py27Dict
            copy of self
        """
        new = Py27Dict()

        # First copy the keylist to the new object
        new.keylist = self.keylist.copy()

        # Copy keys into backing dict
        for k, v in self.items():  # type: ignore[no-untyped-call]
            new[k] = v

        return new

    def pop(self, key, default=None):  # type: ignore[no-untyped-def]
        """
        Pops the value at key from the dict if it exists, return default otherwise

        Parameters
        ----------
        key: hashable
            key to remove
        default: Any
            value to return if key is not found

        Returns
        -------
        Any
            value of key if found or default
        """
        value = super().pop(key, default)
        self.keylist.remove(key)  # type: ignore[no-untyped-call]
        return value

    def popitem(self):  # type: ignore[no-untyped-def]
        """
        Pops an element from the dict and returns the item.

        Returns
        -------
        tuple
            (key, value) pair of an element if found or None if dict is empty
        """
        if self:
            key = self.keylist.pop()  # type: ignore[no-untyped-call]
            value = self[key] if key else None

            del self[key]  # type: ignore[no-untyped-call]
            return key, value

        return None

    def __iter__(self) -> Iterator[str]:
        """
        Default iterator

        Returns
        -------
        iterator
        """
        return self.keylist.__iter__()

    def __str__(self) -> str:
        """
        Override to minic exact Python2.7 str(dict_obj)

        Returns
        -------
        str
        """
        string = "{"

        for i, key in enumerate(self):
            string += ", " if i > 0 else ""
            if isinstance(key, ("".__class__, bytes)):
                string += f"{key.__repr__()}: "
            else:
                string += f"{key}: "

            if isinstance(self[key], ("".__class__, bytes)):
                string += str(self[key].__repr__())
            else:
                string += str(self[key])

        string += "}"
        return string

    def __repr__(self) -> str:
        """
        Create a string version of this dict

        Returns
        -------
        str
        """
        return self.__str__()

    def keys(self):  # type: ignore[no-untyped-def]
        """
        Returns keys ordered using Python2.7 iteration alogrithm

        Returns
        -------
        list
            list of keys
        """
        return self.keylist.keys()

    def values(self):  # type: ignore[no-untyped-def]
        """
        Returns values ordered using Python2.7 iteration algorithm

        Returns
        -------
        list
            list of values
        """
        return [self[k] for k in self]

    def items(self):  # type: ignore[no-untyped-def]
        """
        Returns items ordered using Python2.7 iteration algorithm

        Returns
        -------
        list
            list of items
        """
        return [(k, self[k]) for k in self]

    def setdefault(self, key, default):  # type: ignore[no-untyped-def]
        """
        Retruns the value of a key if the key exists. Otherwise inserts key with the default value

        Parameters
        ----------
        key: hashable
        default: Any

        Returns
        -------
        Any
        """
        if key not in self:
            self[key] = default
        return self[key]


def deepcopy_in_place(doc: Any) -> bool:
    """
    Kept for compatibility; the editors no longer use it. Would turn `doc` into what `copy.deepcopy(doc)`
    returns, in place, and return True, when no later reader can tell the difference; returns False, which
    leaves `doc` as it was, whenever that is not proven. It now always returns False: the caller makes the
    deep copy itself.
    """
    return False


def deepcopy_except_path(doc: Any, path: Any) -> Any:
    """
    Kept for compatibility; the editors no longer use it. Would return `copy.deepcopy(doc)` of a
    Swagger/OpenAPI document that shares the path items other than doc["paths"][path] with `doc`, or None
    when that is not proven the same as a deepcopy. It now always returns None: the caller makes the deep
    copy itself. CowPaths shares path items between copies instead.
    """
    return None


# Copy-on-write path items for the API editors, so that the deep copy each editor makes of its document does
# not copy every path item again. See CowPaths.


def _refuse(*_args: Any, **_kwargs: Any) -> NoReturn:
    raise RuntimeError("CowPaths storage read directly; use the mapping methods")


class _Lazy:
    """
    The storage value of a CowPaths item that is still frozen: its one instance, `_Lazy.INSTANCE`. Only
    `is _Lazy.INSTANCE` may touch it: every other use raises, so code that reads CowPaths storage past its
    methods fails instead of going on with a wrong value. That includes attribute access, and so
    isinstance() against any other class (it falls back to __class__, and only an AttributeError is
    swallowed), copy and pickle (they look up __deepcopy__/__reduce_ex__ on the object), and json (its
    error message reads __class__). Operators it does not define (`<`, `+`, `[k]`) already raise
    TypeError. Name it with `_storage_repr`.

    The instance is a class attribute, not a module global: inspect.getmembers(module, predicate),
    which pydoc and bin/public_interface.py run on every module, passes every global to the predicate,
    and an isinstance() predicate would raise on it. Nothing walks the members of a private class.
    """

    __slots__ = ()
    INSTANCE: ClassVar["_Lazy"]
    __getattribute__ = __bool__ = __eq__ = __ne__ = __hash__ = _refuse
    __iter__ = __len__ = __repr__ = __str__ = __format__ = _refuse
    __reduce__ = __reduce_ex__ = __copy__ = __deepcopy__ = _refuse


_Lazy.INSTANCE = _Lazy()


def _storage_repr(value: Any) -> str:
    """repr() of one CowPaths storage value, for debugging: _Lazy.INSTANCE itself refuses repr()."""
    return "<frozen path item>" if value is _Lazy.INSTANCE else repr(value)


class _Frozen:
    """
    One frozen path item of CowPaths: `item`, an object nothing outside CowPaths can reach, which
    copy.deepcopy copies to a tree just like itself (`_copies_to_itself`); and `ok`, the cached verdict of
    the editors' path-item check on it (None: not run yet). Shared by every copy that has not read the
    item, and never changed (`ok` aside).
    """

    __slots__ = ("item", "ok")

    def __init__(self, item: Any) -> None:
        self.item = item
        self.ok: bool | None = None


def _unshared(items: list[Any], memo: dict[int, Any]) -> bool:
    """
    Whether copying each of `items` with a deepcopy of its own gives what one copy.deepcopy of them all,
    with `memo`, would give: no object the deepcopy memo would keep shared (anything but the leaves
    copy.deepcopy returns as they are) is reached twice from `items` or is already in `memo`. That
    includes a Py27Dict: copy.deepcopy memoizes what `Py27Dict.__deepcopy__` returns, so a Py27Dict
    reached twice stays shared in a deepcopy. Only dicts, lists and
    Py27Dicts are walked into.
    """
    seen: set[int] = set()
    stack = list(items)
    while stack:
        x = stack.pop()
        t = type(x)
        if t in _DEEPCOPY_RETURNS_SAME:
            continue
        i = id(x)
        if i in seen or i in memo:
            return False
        seen.add(i)
        if t is list:
            stack.extend(x)
        elif t is dict or t is Py27Dict:
            stack.extend(dict.values(x))
    return True


def _copies_to_itself(x: Any) -> bool:
    """
    Whether copy.deepcopy(x) builds a tree just like `x` (`x` holds no container twice): only dicts, lists
    and Py27Dicts whose one attribute is a key table that re-adds to itself (`Py27Keys._readd_is_same`,
    found out and cached here), with keys and leaves that copy.deepcopy returns as they are.
    """
    stack = [x]
    while stack:
        x = stack.pop()
        t = type(x)
        if t in _DEEPCOPY_RETURNS_SAME:
            continue
        if t is list:
            stack.extend(x)
            continue
        if t is Py27Dict:
            attrs = x.__dict__
            keylist = attrs.get("keylist")
            if len(attrs) != 1 or type(keylist) is not Py27Keys:
                return False
            if keylist._readd_is_same is None:
                keylist.__deepcopy__({})  # type: ignore[no-untyped-call]  # finds out
            if not keylist._readd_is_same:
                return False
        elif t is not dict:
            return False
        for k in dict.keys(x):
            if type(k) not in _DEEPCOPY_RETURNS_SAME:
                return False
        stack.extend(dict.values(x))
    return True


class CowPaths(Py27Dict):
    """
    The "paths" of a Swagger/OpenAPI document, as a Py27Dict whose path items are shared copy-on-write
    between deep copies.

    The dict's own storage holds every key, so len, `in`, json and C code that sizes the dict see the real
    thing, and `keylist` is the usual Python 2.7 key table. A storage value is either the item's real
    object (read or written since the last copy: its key is in `_mat`) or `_Lazy.INSTANCE`, for an item
    frozen in `_frozen`. Reading a frozen item gives copy.deepcopy of its frozen object: a tree just like it, which is
    what a deepcopy of the whole document would have built.

    `copy.deepcopy` freezes a deepcopy of each item read since the last copy and shares every other frozen
    item, so it costs O(items read), plus O(keys) of C work and the key table's copy, instead of a walk of
    the whole document. A read item whose deepcopy would not copy to itself is not frozen: the copy gets
    that deepcopy as its own real value. When the read items share a container with each other or with
    the memo (a deepcopy would keep it shared), the copy is a plain Py27Dict deepcopy.

    Frozen objects never leave this class: a read gets a fresh copy, and a copy freezes a copy of a read
    item, never the item itself. Nothing may read the storage past these methods (`dict.get(paths, k)`,
    `dict.items(paths)`): it would see `_Lazy.INSTANCE`, which raises on any use but `is`. Enforced by
    tests/utils/test_cow_paths_invariants.py: every dict method is overridden or vetted, no code outside
    this module calls dict's methods unbound, and an event reads at most 2 frozen items.
    """

    # Shared by copies, so never changed in place: a copy that freezes items makes a new one. May hold
    # stale entries for keys read, written or removed since; only keys whose storage value is
    # _Lazy.INSTANCE are looked up.
    _frozen: dict[Any, _Frozen]
    _mat: set[Any]
    # The frozen keys whose item is not known to pass the editors' path-item check (keys_to_check).
    _pending: set[Any]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._frozen = {}
        self._mat = set()
        self._pending = set()
        super().__init__(*args, **kwargs)

    @classmethod
    def adopt(cls, paths: Py27Dict) -> Py27Dict:
        """
        A CowPaths with the items and the key table of `paths`, a Py27Dict nothing else refers to (an
        editor's own fresh copy). Returns `paths` itself when it has other attributes than its key table.
        """
        if type(paths) is not Py27Dict or paths.__dict__.keys() != {"keylist"}:
            return paths
        new = cls.__new__(cls)
        new.keylist = paths.keylist
        new._frozen = {}
        new._mat = set(dict.keys(paths))
        new._pending = set()
        dict.update(new, dict.items(paths))  # storage order, as a copy keeps it
        return new

    def __getitem__(self, key: Any) -> Any:
        v = dict.__getitem__(self, key)
        if v is _Lazy.INSTANCE:
            v = copy.deepcopy(self._frozen[key].item)
            dict.__setitem__(self, key, v)
            self._mat.add(key)
            self._pending.discard(key)
        return v

    def get(self, key: Any, default: Any = None) -> Any:
        return self[key] if key in self else default  # noqa: SIM401  (this is get)

    def __setitem__(self, key: Any, value: Any) -> None:
        super().__setitem__(key, value)  # type: ignore[no-untyped-call]
        self._mat.add(key)
        self._pending.discard(key)

    def __delitem__(self, key: Any) -> None:
        super().__delitem__(key)  # type: ignore[no-untyped-call]
        self._mat.discard(key)
        self._pending.discard(key)

    def clear(self) -> None:
        super().clear()
        self._frozen = {}
        self._mat = set()
        self._pending = set()

    def pop(self, key, default=None):  # type: ignore[no-untyped-def]
        if key not in self:
            return default
        value = self[key]
        del self[key]
        return value

    def _as_py27dict(self) -> Py27Dict:
        """A Py27Dict with this key table (the same object) and the same items, every one read."""
        new = Py27Dict.__new__(Py27Dict)
        new.keylist = self.keylist
        for k in list(dict.keys(self)):  # storage order, as a copy keeps it
            dict.__setitem__(new, k, self[k])
        return new

    def __copy__(self) -> Py27Dict:
        return self.copy()

    def __reduce_ex__(self, protocol):  # type: ignore[no-untyped-def]
        return self._as_py27dict().__reduce_ex__(protocol)

    def __reduce__(self):  # type: ignore[no-untyped-def]
        return self._as_py27dict().__reduce__()  # type: ignore[no-untyped-call]

    # dict union, as on the equivalent Py27Dict. `|` and `|=` are dict's C code: today `|` reads a dict
    # subclass that overrides __iter__ through keys() and __getitem__, but `|=` writes the storage past
    # __setitem__ (so past the key table and `_mat`).
    def __or__(self, other: Any) -> Any:
        if not isinstance(other, dict):
            return NotImplemented
        return dict.__or__(self._as_py27dict(), other)

    def __ror__(self, other: Any) -> Any:
        if not isinstance(other, dict):
            return NotImplemented
        return dict.__or__(other, self._as_py27dict())

    def __ior__(self, other: Any) -> "CowPaths":
        self.update(other)  # type: ignore[no-untyped-call]
        return self

    def __eq__(self, other: object) -> bool:
        for k in self:
            self[k]  # read
        if isinstance(other, CowPaths):
            for k in other:
                other[k]
        return dict.__eq__(self, other)

    def __ne__(self, other: object) -> bool:
        return not self == other

    __hash__ = None  # type: ignore[assignment]

    def keys_to_check(self, passes: Callable[[Any], bool]) -> list[Any]:
        """
        The keys, in Python 2.7 order, whose item the editors' path-item check must still see: every item
        read or written since the last copy, and every frozen item that `passes` (that check, run on the
        frozen object, which it must only read) refuses. The verdict is cached on the frozen item, which
        the copies that have not read it share, so each item is checked once.
        """
        pending = self._pending
        for k in list(pending):
            frozen = self._frozen[k]
            if frozen.ok is None:
                frozen.ok = passes(frozen.item)
            if frozen.ok:
                pending.discard(k)
        if not pending and not self._mat:
            return []
        return [k for k in self.keylist if k in pending or k in self._mat]

    def __deepcopy__(self, memo):  # type: ignore[no-untyped-def]
        frozen, pending, own = self._frozen, set(self._pending), {}
        if self._mat:
            keys = list(self._mat)
            items = [dict.__getitem__(self, k) for k in keys]
            if not _unshared(items, memo):
                return copy.deepcopy(self._as_py27dict(), memo)
            frozen = dict(frozen)
            fresh: dict[int, Any] = {}  # one memo for the items: none shares anything with another
            for k, item in zip(keys, items, strict=True):
                c = copy.deepcopy(item, fresh)
                if _copies_to_itself(c):
                    frozen[k] = _Frozen(c)
                    pending.add(k)
                else:
                    own[k] = c
        new = CowPaths.__new__(CowPaths)
        new.keylist = copy.deepcopy(self.keylist, memo)
        new._frozen = frozen
        new._mat = set(own)
        new._pending = pending
        dict.update(new, dict.fromkeys(dict.keys(self), _Lazy.INSTANCE))
        for k, c in own.items():
            dict.__setitem__(new, k, c)
        return new


# The same copy-on-write paths from the optional native package py27dict (`aws-sam-translator[fast]`), when
# a compatible release is installed. Its frozen items, key table and deep copies are native; the path-item
# check stays in Python (BaseEditor._path_item_passes). Without it, editors use CowPaths, with the same
# output.
_PY27DICT_VERSIONS = ((0, 1), (0, 2))  # the releases this module works with, [from, to): requirements/fast.txt


def _py27dict_api(module: Any) -> tuple[Any, Any] | None:
    """
    py27dict's (CowDict, Flavor), or None when `module` is None (not installed), has no CowDict (the 0.0.1
    placeholder), or is a release outside _PY27DICT_VERSIONS.
    """
    if module is None:
        return None
    try:
        version = tuple(int(part) for part in str(module.__version__).split(".")[:2])
    except (AttributeError, ValueError):
        return None
    cow_dict, flavor = getattr(module, "CowDict", None), getattr(module, "Flavor", None)
    low, high = _PY27DICT_VERSIONS
    if cow_dict is None or flavor is None or not low <= version < high:
        return None
    return cow_dict, flavor


try:
    import py27dict as _py27dict  # type: ignore[import-not-found, unused-ignore]
except ImportError:  # pragma: no cover
    _py27dict = None  # type: ignore[assignment, unused-ignore]
_PY27DICT_API = _py27dict_api(_py27dict)

NativePaths: Any = None
if _PY27DICT_API is not None:
    _CowDict: Any = _PY27DICT_API[0]
    _Flavor: Any = _PY27DICT_API[1]

    class NativePaths(_CowDict, Py27Dict):  # type: ignore[no-redef, misc, unused-ignore]
        """
        CowPaths' design with a native store (py27dict.CowDict): the "paths" of a Swagger/OpenAPI document,
        as a Py27Dict whose path items are shared copy-on-write between deep copies. Every dict method is
        CowDict's own; tests/utils/test_cow_paths_invariants.py checks both classes.
        """

        flavor = _Flavor(Py27Dict, Py27Keys, dummy=Py27Keys.DUMMY, atoms=(Py27UniStr, Py27LongInt))


# The class adopt_paths uses, and every copy-on-write paths class the editors recognize.
PATHS_CLASS: Any = NativePaths if NativePaths is not None else CowPaths
COW_PATHS_TYPES: tuple[type, ...] = (CowPaths,) if NativePaths is None else (CowPaths, NativePaths)


def adopt_paths(doc: dict[str, Any]) -> Any:
    """
    Gives an editor's own fresh copy `doc` copy-on-write paths (`NativePaths` with py27dict, else
    `CowPaths`), and returns doc["paths"].
    """
    paths = doc["paths"]
    if type(paths) is Py27Dict:
        cow = PATHS_CLASS.adopt(paths)
        if cow is not paths:
            doc["paths"] = paths = cow
    return paths


def _convert_to_py27_type(original):  # type: ignore[no-untyped-def]
    if isinstance(original, ("".__class__, bytes)):
        # these are strings, return the Py27UniStr instance of the string
        return Py27UniStr(original)

    if isinstance(original, int) and original > Py27LongInt.PY2_MAX_INT:
        # only convert long int to Py27LongInt
        return Py27LongInt(original)

    if isinstance(original, list):
        return [_convert_to_py27_type(item) for item in original]  # type: ignore[no-untyped-call]

    if isinstance(original, dict):
        # Recursively convert dict items
        key_list = original.keys()
        new_dict = Py27Dict()
        for key in key_list:
            new_dict[Py27UniStr(key)] = _convert_to_py27_type(original[key])  # type: ignore[no-untyped-call]
        return new_dict

    # Anything else does not require conversion
    return original


def _template_has_api_resource(template):  # type: ignore[no-untyped-def]
    """
    Returns true if the template contains at lease one explicit or implicit AWS::Serverless::Api resource
    """
    for resource_dict in template.get("Resources", {}).values():
        if isinstance(resource_dict, dict) and resource_dict.get("Type") == "AWS::Serverless::Api":
            # i.e. an excplicit API is defined in the template
            return True

        if isinstance(resource_dict, dict) and resource_dict.get("Type") in [
            "AWS::Serverless::Function",
            "AWS::Serverless::StateMachine",
        ]:
            events = resource_dict.get("Properties", {}).get("Events", {})
            if isinstance(events, dict):
                for event_dict in events.values():
                    # An explicit or implicit API is referenced
                    if event_dict and isinstance(event_dict, dict) and event_dict.get("Type") == "Api":
                        return True

    return False


def _template_has_httpapi_resource_with_default_authorizer(template):  # type: ignore[no-untyped-def]
    """
    Returns true if the template contains at least one AWS::Serverless::HttpApi resource with DefaultAuthorizer configured
    """
    # Check whether DefaultAuthorizer is defined in Globals.HttpApi
    has_global_httpapi_default_authorizer = False
    if "Globals" in template and isinstance(template["Globals"], dict):
        globals_dict = template["Globals"]
        if "HttpApi" in globals_dict and isinstance(globals_dict["HttpApi"], dict):
            globals_httpapi_dict = globals_dict["HttpApi"]
            if "Auth" in globals_httpapi_dict and isinstance(globals_httpapi_dict["Auth"], dict):
                has_global_httpapi_default_authorizer = bool(globals_httpapi_dict["Auth"].get("DefaultAuthorizer"))

    # Check if there is explicit HttpApi resource
    for resource_dict in template.get("Resources", {}).values():
        if isinstance(resource_dict, dict) and resource_dict.get("Type") == "AWS::Serverless::HttpApi":
            auth = resource_dict.get("Properties", {}).get("Auth", {})
            if (
                auth and isinstance(auth, dict) and auth.get("DefaultAuthorizer")
            ) or has_global_httpapi_default_authorizer:
                return True

    # Check if there is any httpapi event for implicit api
    if has_global_httpapi_default_authorizer:
        for resource_dict in template.get("Resources", {}).values():
            if isinstance(resource_dict, dict) and resource_dict.get("Type") == "AWS::Serverless::Function":
                events = resource_dict.get("Properties", {}).get("Events", {})
                if isinstance(events, dict):
                    for event_dict in events.values():
                        if event_dict and isinstance(event_dict, dict) and event_dict.get("Type") == "HttpApi":
                            return True

    return False
