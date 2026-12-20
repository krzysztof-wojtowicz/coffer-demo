import datetime as dt
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from coffer.analytics.month import TxView
from coffer.core.db import get_owned
from coffer.core.months import parse_month
from coffer.transactions.models import Category, Transaction
from coffer.transactions.schemas import TransactionCreate, TransactionUpdate


class UnknownCategoryError(Exception):
    pass


def get_category(db: Session, category_id: int) -> Category | None:
    return db.get(Category, category_id)


def list_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name)))


def create(db: Session, user_id: int, data: TransactionCreate) -> Transaction:
    if data.category_id is None:
        category = db.scalars(select(Category).where(Category.is_default.is_(True))).first()
    else:
        category = db.get(Category, data.category_id)
    if category is None:
        raise UnknownCategoryError
    tx = Transaction(
        user_id=user_id,
        date=data.date,
        amount=data.amount,
        description=data.description,
        category=category,
        source="manual",
    )
    db.add(tx)
    db.commit()
    return tx


def update(
    db: Session, user_id: int, transaction_id: int, data: TransactionUpdate
) -> Transaction | None:
    tx = get_owned(db, Transaction, user_id, transaction_id)
    if tx is None:
        return None
    if data.category_id is not None:
        category = db.get(Category, data.category_id)
        if category is None:
            raise UnknownCategoryError
        tx.category = category  # keeps the loaded relationship in sync for the response
    if data.date is not None:
        tx.date = data.date
    if data.amount is not None:
        tx.amount = data.amount
    if data.description is not None:
        tx.description = data.description
    db.commit()
    return tx


@dataclass
class BulkItem:
    date: dt.date
    amount: Decimal
    description: str
    category_id: int
    needs_review: bool = False


def bulk_create(db: Session, user_id: int, items: list[BulkItem], source: str) -> int:
    """Adds transactions without committing; the caller owns the commit."""
    for item in items:
        db.add(
            Transaction(
                user_id=user_id,
                date=item.date,
                amount=item.amount,
                description=item.description[:500],
                category_id=item.category_id,
                source=source,
                needs_review=item.needs_review,
            )
        )
    db.flush()
    return len(items)


def list_for_user(db: Session, user_id: int, month: str | None) -> list[Transaction]:
    stmt = select(Transaction).where(Transaction.user_id == user_id)
    if month is not None:
        start, end = parse_month(month)
        stmt = stmt.where(Transaction.date >= start, Transaction.date < end)
    stmt = stmt.order_by(Transaction.date.desc(), Transaction.id.desc())
    return list(db.scalars(stmt))


def delete(db: Session, user_id: int, transaction_id: int) -> bool:
    tx = get_owned(db, Transaction, user_id, transaction_id)
    if tx is None:
        return False
    db.delete(tx)
    db.commit()
    return True


def list_views(db: Session, user_id: int, start: dt.date, end: dt.date) -> list[TxView]:
    # Column select (not entities) so the joined Transaction.category load adds no second join.
    rows = db.execute(
        select(
            Transaction.date,
            Transaction.amount,
            Category.id,
            Category.name,
            Category.in_budget,
        )
        .join(Category, Category.id == Transaction.category_id)
        .where(Transaction.user_id == user_id, Transaction.date >= start, Transaction.date < end)
        .order_by(Transaction.date, Transaction.id)
    )
    return [TxView(d, amount, cid, name, in_budget) for d, amount, cid, name, in_budget in rows]


@dataclass(frozen=True)
class TxRow:
    """A transaction as shown to the advisor: no ids."""

    date: dt.date
    amount: Decimal
    description: str
    category_name: str


@dataclass(frozen=True)
class TxExport:
    date: dt.date
    amount: Decimal
    category_name: str
    in_budget: bool
    description: str


def search(
    db: Session,
    user_id: int,
    text: str | None = None,
    category: str | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    limit: int = 20,
) -> list[TxRow]:
    """Newest first; `date_to` is inclusive; at most 50 rows."""
    stmt = (
        select(Transaction.date, Transaction.amount, Transaction.description, Category.name)
        .join(Category, Category.id == Transaction.category_id)
        .where(Transaction.user_id == user_id)
    )
    if text:
        stmt = stmt.where(Transaction.description.icontains(text, autoescape=True))
    if category:
        stmt = stmt.where(func.lower(Category.name) == category.strip().lower())
    if date_from:
        stmt = stmt.where(Transaction.date >= date_from)
    if date_to:
        stmt = stmt.where(Transaction.date <= date_to)
    stmt = stmt.order_by(Transaction.date.desc(), Transaction.id.desc()).limit(min(limit, 50))
    return [TxRow(*row) for row in db.execute(stmt)]


def export_rows(db: Session, user_id: int, start: dt.date, end: dt.date) -> list[TxExport]:
    """The user's transactions in [start, end), oldest first, for the advisor's chart sandbox."""
    stmt = (
        select(
            Transaction.date,
            Transaction.amount,
            Category.name,
            Category.in_budget,
            Transaction.description,
        )
        .join(Category, Category.id == Transaction.category_id)
        .where(Transaction.user_id == user_id, Transaction.date >= start, Transaction.date < end)
        .order_by(Transaction.date, Transaction.id)
    )
    return [TxExport(*row) for row in db.execute(stmt)]


def normalize_description(description: str) -> str:
    """Collapse whitespace and casefold: the shared key for dedup and category hints."""
    return " ".join(description.split()).casefold()


def dedup_keys(
    db: Session, user_id: int, start: dt.date, end: dt.date
) -> Counter[tuple[dt.date, Decimal, str]]:
    """Counts (date, amount, normalized description) of the user's transactions in [start, end)."""
    counter: Counter[tuple[dt.date, Decimal, str]] = Counter()
    rows = db.execute(
        select(Transaction.date, Transaction.amount, Transaction.description).where(
            Transaction.user_id == user_id, Transaction.date >= start, Transaction.date < end
        )
    )
    for d, amount, description in rows:
        counter[(d, amount, normalize_description(description))] += 1
    return counter


def category_hints(db: Session, user_id: int) -> dict[str, str]:
    """Normalized description -> category name of the user's newest non-review transaction."""
    key = func.lower(func.regexp_replace(func.trim(Transaction.description), r"\s+", " ", "g"))
    rows = db.execute(
        select(key, Category.name)
        .join(Category, Category.id == Transaction.category_id)
        .where(Transaction.user_id == user_id, Transaction.needs_review.is_(False))
        .ext(distinct_on(key))
        .order_by(key, Transaction.date.desc(), Transaction.id.desc())
    )
    return {normalize_description(description): name for description, name in rows}
