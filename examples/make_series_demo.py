"""Create a synthetic set of backups in a new directory, without overwriting files."""
import argparse
from pathlib import Path
import sqlite3

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("new_directory", type=Path)
args = parser.parse_args()
args.new_directory.mkdir()
for name, order_count in (("latest.sqlite", 1), ("previous.sqlite", 2)):
    conn = sqlite3.connect(args.new_directory / name)
    try:
        conn.executescript("""
            CREATE TABLE customers(id INTEGER PRIMARY KEY);
            CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id));
            INSERT INTO customers VALUES (1);
        """)
        conn.executemany("INSERT INTO orders VALUES (?, 1)", ((i,) for i in range(order_count)))
        conn.commit()
    finally:
        conn.close()
