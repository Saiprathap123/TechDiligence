import os
from functools import cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class PersistenceUnavailable(Exception):
    pass


def database_url() -> URL:
    try:
        url = make_url(os.environ.get("DATABASE_URL", ""))
    except ArgumentError:
        raise PersistenceUnavailable from None
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise PersistenceUnavailable
    return url.set(drivername="postgresql+psycopg")


@cache
def get_engine() -> Engine:
    return create_engine(
        database_url(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=0,
        pool_timeout=5,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=5000 -c lock_timeout=2000",
        },
    )
