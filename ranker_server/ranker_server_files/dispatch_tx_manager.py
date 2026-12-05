import threading

from ranker_server_files.dispatch_tx import (
    FAIL,
    IN_PROGRESS,
    SUCCESS,
    DispatchTransaction,
    SourceIdentity,
)


class DispatchTxManager:
    def __init__(self, repository):
        self.repository = repository
        self._lock = threading.RLock()

    def initialize(self):
        initialize = getattr(self.repository, "initialize", None)
        if initialize is not None:
            return initialize()

    def claim(self, items, status=IN_PROGRESS):
        identities = [SourceIdentity.from_value(item) for item in items]
        if not identities:
            raise ValueError("dispatch transaction requires at least one item")
        with self._lock:
            create = getattr(self.repository, "create_transaction", None)
            if create is None:
                create = self.repository.create
            result = create(identities, status=status)
            if isinstance(result, int):
                return DispatchTransaction(
                    tx_id=result,
                    status=status,
                    items=tuple(identities),
                )
            return result

    def claim_retry(self, tx_id):
        with self._lock:
            claim_fail = getattr(self.repository, "claim_fail", None)
            if claim_fail is None:
                return False
            return bool(claim_fail(tx_id))

    def success(self, tx_id):
        with self._lock:
            mark = getattr(self.repository, "mark_success", None)
            if mark is None:
                mark = self.repository.success
            return mark(tx_id)

    def fail(self, tx_id, error):
        with self._lock:
            mark = getattr(self.repository, "mark_fail", None)
            if mark is None:
                mark = self.repository.fail
            return mark(tx_id, error)

    def get(self, tx_id):
        getter = getattr(self.repository, "get_transaction", None)
        if getter is None:
            getter = self.repository.get
        return getter(tx_id)

    def load_active(self):
        loader = getattr(self.repository, "load_active", None)
        if loader is not None:
            return loader()
        return self.load_by_status(IN_PROGRESS, FAIL)

    def load_successful(self):
        loader = getattr(self.repository, "load_successful", None)
        if loader is not None:
            return loader()
        return self.load_by_status(SUCCESS)

    def load_by_status(self, *statuses):
        loader = getattr(self.repository, "load_by_status", None)
        if loader is not None:
            return loader(*statuses)
        active_loader = getattr(self.repository, "load_active", None)
        successful_loader = getattr(self.repository, "load_successful", None)
        transactions = []
        if active_loader is not None:
            transactions.extend(active_loader())
        if successful_loader is not None:
            transactions.extend(successful_loader())
        wanted = set(statuses)
        return [
            transaction for transaction in transactions
            if transaction.status in wanted
        ]

    def claimed_identities(self):
        loader = getattr(self.repository, "all_item_identities", None)
        if loader is None:
            loader = self.repository.claimed_identities
        return set(loader())

    def items_for(self, tx_id):
        loader = getattr(self.repository, "items_for", None)
        if loader is None:
            raise AttributeError("repository has no items_for")
        return list(loader(tx_id))

    def close(self):
        close = getattr(self.repository, "close", None)
        if close is not None:
            return close()


DispatchTransactionManager = DispatchTxManager
