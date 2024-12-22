# CoreDb

## Overview

CoreDb is a simple in-memory database implemented in Python. It supports basic SQL operations such as `CREATE TABLE`, `INSERT`, `SELECT`, `UPDATE`, and `DELETE`. 

~~The database is backed by a JSON file for persistence.~~

The database is backed by MessagePack.

## Features

- Create tables with specified columns and data types.
- Insert rows into tables.
- Select rows from tables with optional filtering.
- Update rows in tables based on conditions.
- Delete rows from tables based on conditions.

## TODO:

- [X] Indexing: Implement indexing to improve the performance of SELECT queries.

- [X] Transactions: Add support for transactions to ensure atomicity, consistency, isolation, and durability (ACID properties). (just basic support)

- [ ] Joins: Support SQL joins (INNER JOIN, LEFT JOIN, etc.) to allow querying across multiple tables.

- [ ] Constraints: Implement constraints such as primary keys, foreign keys, unique constraints, and not-null constraints.

- [ ] Aggregate Functions: Add support for aggregate functions like COUNT, SUM, AVG, MIN, and MAX.

- [ ] Order By: Implement the ORDER BY clause to allow sorting of query results.

- [ ] Group By: Add support for the GROUP BY clause to group rows that have the same values in specified columns.

- [ ] Limit and Offset: Implement LIMIT and OFFSET clauses to control the number of rows returned by a query.

## Setup

Instructions to set up the project environment.

```sh
# Create a virtual environment
python -m venv .venv

# Activate the virtual environment
# On Windows
.venv\Scripts\activate
# On macOS/Linux
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

## Usage

Here's an example of how to use CoreDb:

```python
from coredb.database import Database

# Initialize the database with a file
db = Database('database.db')

# Create a table
db.execute("CREATE TABLE users (id int, name str, email str)")

# Insert rows into the table
db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")

# Select rows from the table
print(db.execute("SELECT * FROM users WHERE name='John Doe'"))

# Update rows in the table
db.execute("UPDATE users SET email='john.doe@example.com' WHERE name='John Doe'")

# Delete rows from the table
db.execute("DELETE FROM users WHERE name='John Doe'")
```

## Running Tests

Instructions to run the tests.

```sh
# Run tests
pytest

# Run tests with coverage
coverage run -m pytest

# Generate coverage report
coverage report
coverage html
```

# License

This project is licensed under the MIT License.
