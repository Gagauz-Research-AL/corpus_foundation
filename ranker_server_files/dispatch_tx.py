from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable


IN_PROGRESS = "in_progress"
FAIL = "fail"
SUCCESS = "success"
ACTIVE_STATUSES = (IN_PROGRESS, FAIL)
VALID_STATUSES = frozenset(ACTIVE_STATUSES + (SUCCESS,))


def utc_now_iso():
    return datetime.now(timezone.utc).isoformat()


def _coerce_text(value):
    if value is None:
        return ""
    return str(value)


def _coerce_int(value, field_name):
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{field_name} must be an integer")
        try:
            return int(text)
        except ValueError:
            raise ValueError(f"{field_name} must be an integer") from None
    raise ValueError(f"{field_name} must be an integer")


@dataclass(frozen=True, order=True)
class SourceIdentity:
    file_name: str
    relative_path: str
    page_nr: int
    sentence_index: int

    def __post_init__(self):
        object.__setattr__(self, "file_name", _coerce_text(self.file_name))
        object.__setattr__(self, "relative_path", _coerce_text(self.relative_path))
        object.__setattr__(self, "page_nr", _coerce_int(self.page_nr, "page_nr"))
        object.__setattr__(
            self, "sentence_index",
            _coerce_int(self.sentence_index, "sentence_index"),
        )

    @classmethod
    def from_value(cls, value):
        if isinstance(value, cls):
            return value
        if not isinstance(value, dict):
            raise ValueError("source identity must be a mapping")
        source = value.get("source") if "source" in value else value
        if not isinstance(source, dict):
            raise ValueError("source identity must be a mapping")
        return cls(
            file_name=_coerce_text(source.get("file_name")),
            relative_path=_coerce_text(source.get("relative_path")),
            page_nr=_coerce_int(source.get("page_nr"), "page_nr"),
            sentence_index=_coerce_int(
                source.get("sentence_index"), "sentence_index",
            ),
        )

    from_mapping = from_value
    from_dict = from_value

    @classmethod
    def try_from_value(cls, value):
        try:
            return cls.from_value(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def from_sentence(cls, sentence):
        return cls(
            file_name=_coerce_text(sentence.get("file_name")),
            relative_path=_coerce_text(sentence.get("relative_path")),
            page_nr=_coerce_int(sentence.get("page_nr"), "page_nr"),
            sentence_index=_coerce_int(
                sentence.get("sentence_index"), "sentence_index",
            ),
        )

    def as_tuple(self):
        return (
            self.file_name,
            self.relative_path,
            self.page_nr,
            self.sentence_index,
        )

    @property
    def key(self):
        return self.as_tuple()


@dataclass(frozen=True)
class DispatchTransaction:
    tx_id: int
    status: str
    error: str = None
    created_at: str = ""
    updated_at: str = ""
    items: tuple = field(default_factory=tuple)

    def __post_init__(self):
        if self.status not in VALID_STATUSES:
            raise ValueError(f"unknown dispatch status: {self.status!r}")
        object.__setattr__(self, "items", tuple(self.items))

    @property
    def is_active(self):
        return self.status in ACTIVE_STATUSES

    @property
    def item_count(self):
        return len(self.items)

    @property
    def identities(self):
        return self.items


@runtime_checkable
class DispatchTransactionRepository(Protocol):
    def initialize(self):
        ...

    def create_transaction(self, items, status=IN_PROGRESS):
        ...

    def get_transaction(self, tx_id):
        ...

    def claim_fail(self, tx_id):
        ...

    def mark_success(self, tx_id):
        ...

    def mark_fail(self, tx_id, error):
        ...

    def load_by_status(self, *statuses):
        ...

    def load_active(self):
        ...

    def load_successful(self):
        ...

    def all_item_identities(self):
        ...

    def items_for(self, tx_id):
        ...

    def close(self):
        ...


Repository = DispatchTransactionRepository
STATUS_IN_PROGRESS = IN_PROGRESS
STATUS_FAIL = FAIL
STATUS_SUCCESS = SUCCESS
