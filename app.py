import logging
import os
import time

from coredb.database import Database

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def log_query_time(no_index_time, with_index_time):
    logging.info(f"Query time without index: {no_index_time}")
    logging.info(f"Query time with index: {with_index_time}")
    if no_index_time > with_index_time:
        logging.warning("The query with index is faster than the query without index")

def benchmark_query(database):
    # insert 100000 rows
    batch_size = 1000
    max_rows = 400000
    for i in range(0, max_rows, batch_size):
        values = ', '.join([f"({j}, 'test{j}', 'test{j}@example.com')" for j in range(i, i + batch_size)])
        database.execute(f"INSERT INTO users VALUES {values}")
    # Without index
    # database.execute("DROP INDEX IF EXISTS idx_users_email;")
    start_no_index = time.perf_counter()
    database.execute("SELECT * FROM users WHERE email = 'test@example.com'")
    duration_no_index = time.perf_counter() - start_no_index

    # With index
    # database.execute("CREATE INDEX idx_users_email ON users(email);")
    database.execute("CREATE INDEX ON users (email)")
    start_with_index = time.perf_counter()
    database.execute("SELECT * FROM users WHERE email = 'test@example.com'")
    duration_with_index = time.perf_counter() - start_with_index

    return duration_no_index, duration_with_index

if os.path.exists('database.db'):
        os.remove('database.db')
# Initialize the database with a file
db = Database('database.db')

# Example usage
db.execute("CREATE TABLE users (id int, name str, email str)")
db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
db.execute("INSERT INTO users VALUES (3, 'Alice Smith', 'alice@example.com'), (4, 'Bob Brown', 'bob@example.com'), (5, 'Charlie Black', 'charlie@example.com')")

print("Before delete:")
print(db.execute("SELECT * FROM users WHERE name='John Doe'"))
print(db._tables)

# Delete a user
db.execute("DELETE FROM users WHERE name='John Doe'")

print("After delete:")
print(db.execute("SELECT * FROM users WHERE name='John Doe'"))
print(db._tables)

# no_index_time, with_index_time = benchmark_query(db)
# print(f"Query time without index: {no_index_time}")
# print(f"Query time with index: {with_index_time}")

# Example usage of logging
log_query_time(*benchmark_query(db))