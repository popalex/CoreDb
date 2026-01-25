"""
CoreDb Demo - Basic CRUD Operations and Index Benchmarking.

This script demonstrates:
1. Table creation and basic CRUD operations
2. Using the new QueryResult and DML result objects
3. Index performance benchmarking with 400K rows
"""

import logging
import os
import time

from coredb.database import Database

# Configure logging for benchmark output
logging.basicConfig(level=logging.INFO, format='%(levelname)s - %(message)s')


def print_separator(title):
    """Print a formatted separator with title."""
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


def benchmark_query(database):
    """Benchmark index performance with 400K rows."""
    batch_size = 1000
    max_rows = 400000
    
    print(f"\n  Inserting {max_rows:,} rows in batches of {batch_size:,}...")
    for i in range(0, max_rows, batch_size):
        values = ', '.join([f"({j}, 'test{j}', 'test{j}@example.com')" for j in range(i, i + batch_size)])
        database.execute(f"INSERT INTO users VALUES {values}")
    print(f"  Done! Total rows: {max_rows:,}")
    
    # Without index
    print("\n  Searching WITHOUT index...")
    start_no_index = time.perf_counter()
    database.execute("SELECT * FROM users WHERE email = 'test@example.com'")
    duration_no_index = time.perf_counter() - start_no_index
    print(f"  Time: {duration_no_index:.4f} seconds")

    # With index
    print("\n  Creating index on email column...")
    database.execute("CREATE INDEX idx_users_email ON users (email)")
    
    print("  Searching WITH index...")
    start_with_index = time.perf_counter()
    database.execute("SELECT * FROM users WHERE email = 'test@example.com'")
    duration_with_index = time.perf_counter() - start_with_index
    print(f"  Time: {duration_with_index:.4f} seconds")

    return duration_no_index, duration_with_index


def main():
    # Clean up any existing database
    if os.path.exists('database.db'):
        os.remove('database.db')
    
    # Initialize the database
    db = Database('database.db')
    
    print_separator("CoreDb Demo - CRUD Operations")
    
    # Create table
    print("\n1. Creating users table...")
    db.execute("CREATE TABLE users (id int, name str, email str)")
    print(f"   Tables: {db.tables()}")
    
    # Insert rows
    print("\n2. Inserting users...")
    result = db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    print(f"   Inserted {result.rows_affected} row")
    
    result = db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    print(f"   Inserted {result.rows_affected} row")
    
    result = db.execute("INSERT INTO users VALUES (3, 'Alice Smith', 'alice@example.com'), (4, 'Bob Brown', 'bob@example.com'), (5, 'Charlie Black', 'charlie@example.com')")
    print(f"   Inserted {result.rows_affected} rows (batch insert)")
    
    # Select rows
    print("\n3. Querying users...")
    result = db.execute("SELECT * FROM users")
    print(f"   Found {result.row_count} users:")
    for row in result:
        print(f"     - {row['name']} ({row['email']})")
    
    # Update a user
    print("\n4. Updating John Doe's email...")
    result = db.execute("UPDATE users SET email='johndoe@newmail.com' WHERE name='John Doe'")
    print(f"   Updated {result.rows_affected} row(s), matched {result.rows_matched}")
    
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    print(f"   John's new email: {result[0]['email']}")
    
    # Delete a user
    print("\n5. Deleting John Doe...")
    result = db.execute("DELETE FROM users WHERE name='John Doe'")
    print(f"   Deleted {result.rows_affected} row(s)")
    
    result = db.execute("SELECT * FROM users")
    print(f"   Remaining users: {result.row_count}")
    
    print_separator("Index Performance Benchmark")
    
    no_index_time, with_index_time = benchmark_query(db)
    
    print_separator("Benchmark Results")
    print(f"\n  Without index: {no_index_time:.4f} seconds")
    print(f"  With index:    {with_index_time:.4f} seconds")
    
    if with_index_time < no_index_time:
        speedup = no_index_time / with_index_time
        print(f"\n  Index speedup: {speedup:.1f}x faster!")
    
    print_separator("Demo Complete")
    
    # Cleanup
    os.remove('database.db')


if __name__ == "__main__":
    main()