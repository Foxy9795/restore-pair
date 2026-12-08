"""Create a tiny example backup without overwriting existing files."""
import argparse
from pathlib import Path
import sqlite3

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
args = parser.parse_args()
with args.output.open("xb"):
    pass
connection = sqlite3.connect(args.output)
try:
    connection.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE customers(id INTEGER PRIMARY KEY);
        CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id));
        INSERT INTO customers VALUES (1);
        INSERT INTO orders VALUES (100, 1), (101, 1);
    """)
finally:
    connection.close()
