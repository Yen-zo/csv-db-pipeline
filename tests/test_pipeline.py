import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from pipeline import load, input_files, validate


EXAMPLE = Path(__file__).resolve().parents[1] / 'examples' / 'orders.csv'


class PipelineContract:
    def test_import_repeat(self):
        first = load([EXAMPLE], self.conn, self.backend)
        self.assertEqual((first.rows, first.inserted, first.duplicates, first.rejected, first.conflicts), (6, 3, 1, 1, 1))
        second = load([EXAMPLE], self.conn, self.backend)
        self.assertEqual((second.inserted, second.duplicates, second.rejected, second.conflicts), (0, 4, 1, 1))
        with self.conn.cursor() if self.backend == 'postgres' else CursorContext(self.conn.cursor()) as cur:
            cur.execute('SELECT order_id, unit_price_cents, quantity FROM csv_orders ORDER BY order_id')
            self.assertEqual(cur.fetchall(), [('EX-001', 1995, 2), ('EX-002', 4500, 1), ('EX-003', 550, 4)])
        self.conn.rollback()

    def test_dry_run(self):
        report = load([EXAMPLE], self.conn, self.backend, dry_run=True)
        self.assertEqual(report.inserted, 3)
        committed = load([EXAMPLE], self.conn, self.backend)
        self.assertEqual(committed.inserted, 3)

    def test_bad_header_rolls_back_all_files(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder) / 'broken.csv'
            broken.write_text('wrong,columns\n1,2\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                load([EXAMPLE, broken], self.conn, self.backend)
        self.assertEqual(load([EXAMPLE], self.conn, self.backend).inserted, 3)

    def test_malformed_csv_rolls_back_all_files(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder) / 'broken.csv'
            broken.write_text('order_id,order_date,customer,quantity,unit_price\n"unclosed', encoding='utf-8')
            import csv
            with self.assertRaises(csv.Error):
                load([EXAMPLE, broken], self.conn, self.backend)
        self.assertEqual(load([EXAMPLE], self.conn, self.backend).inserted, 3)


class CursorContext:
    def __init__(self, cursor): self.cursor = cursor
    def __enter__(self): return self.cursor
    def __exit__(self, *_): self.cursor.close()


class SQLiteTests(PipelineContract, unittest.TestCase):
    backend = 'sqlite'
    def setUp(self): self.conn = sqlite3.connect(':memory:')
    def tearDown(self): self.conn.close()


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'PostgreSQL integration DSN not configured')
class PostgreSQLTests(PipelineContract, unittest.TestCase):
    backend = 'postgres'
    def setUp(self):
        import psycopg
        from psycopg import sql
        import uuid
        self.conn = psycopg.connect(os.environ['TEST_DATABASE_URL'])
        self.schema = 'pipeline_test_' + uuid.uuid4().hex
        with self.conn.cursor() as cur:
            cur.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
            cur.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(self.schema)))
        self.conn.commit()
    def tearDown(self):
        from psycopg import sql
        self.conn.rollback()
        with self.conn.cursor() as cur:
            cur.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
        self.conn.commit()
        self.conn.close()


class ValidationTests(unittest.TestCase):
    def test_validation(self):
        base = dict(order_id='1', order_date='2026-12-01', customer='Demo', quantity='1', unit_price='5.05')
        self.assertEqual(validate(base), ('1', '2026-12-01', 'Demo', 1, 505))
        for key, value in [('order_date', '2026-02-30'), ('quantity', '-1'), ('quantity', '2147483648'), ('unit_price', '3.141'), ('unit_price', '-5'), ('customer', ''), ('order_id', '\x00')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate(dict(base, **{key: value}))
    def test_directory_input(self):
        self.assertEqual(input_files(EXAMPLE.parent), [EXAMPLE])


if __name__ == '__main__':
    unittest.main()
