from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def create_pool(url: str) -> ConnectionPool:
    """Pool that holds no idle connections, so Neon can sleep when nobody is chatting.

    Neon drops connections when it sleeps, so each one is checked before use.
    """
    return ConnectionPool(
        url,
        min_size=0,
        max_size=5,
        max_idle=60,
        open=False,
        check=ConnectionPool.check_connection,
        kwargs={"row_factory": dict_row},
    )
