"""select_all must return every row even though the server caps each response."""
from app.db import select_all


class _Query:
    def __init__(self, rows, a, b, cap):
        self.rows, self.a, self.b, self.cap = rows, a, b, cap

    def execute(self):
        class R:  # noqa: N801 - tiny stand-in for the supabase response
            pass

        r = R()
        # like PostgREST: honour the requested range but never return more than `cap` rows
        r.data = self.rows[self.a : self.b + 1][: self.cap]
        return r


def _server(rows, cap):
    calls = []

    def page(a, b):
        calls.append((a, b))
        return _Query(rows, a, b, cap)

    return page, calls


def test_reads_everything_when_the_server_caps_below_the_page_size():
    rows = [{"i": i} for i in range(2500)]
    page, calls = _server(rows, cap=1000)
    assert select_all(page, page_size=5000) == rows  # asked for 5000/page, server gives 1000
    assert len(calls) == 4  # 3 full pages + 1 empty page to confirm the end


def test_empty_table_and_exact_multiples():
    page, _ = _server([], cap=1000)
    assert select_all(page) == []
    rows = [{"i": i} for i in range(2000)]
    page, _ = _server(rows, cap=1000)
    assert select_all(page) == rows


def test_max_rows_is_a_safety_stop():
    rows = [{"i": i} for i in range(5000)]
    page, _ = _server(rows, cap=1000)
    assert len(select_all(page, max_rows=2000)) == 2000
