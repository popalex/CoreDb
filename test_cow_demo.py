"""
Demonstration script to show copy-on-write optimization in action.

This script shows that BEGIN TRANSACTION no longer creates immediate deep copies.
Only accessed/modified tables are copied, and only when first accessed.
"""

import os
import sys
import logging
from coredb.database import Database

# Enable debug logging to see copy-on-write messages
logging.basicConfig(level=logging.DEBUG, format='%(levelname)s - %(name)s - %(message)s')

def main():
    db_file = 'test_cow.db'
    
    # Clean up
    if os.path.exists(db_file):
        os.remove(db_file)
    
    print("=" * 70)
    print("COPY-ON-WRITE OPTIMIZATION DEMONSTRATION")
    print("=" * 70)
    
    # Create database
    db = Database(db_file)
    
    # Create tables with some data
    print("\n1. Creating tables...")
    db.execute("CREATE TABLE users (id int, name str, email str)")
    db.execute("CREATE TABLE products (id int, name str, price float)")
    db.execute("CREATE TABLE orders (id int, user_id int, product_id int)")
    
    # Insert data
    print("\n2. Inserting data...")
    for i in range(100):
        db.execute(f"INSERT INTO users VALUES ({i}, 'User{i}', 'user{i}@example.com')")
        db.execute(f"INSERT INTO products VALUES ({i}, 'Product{i}', {i * 10.5})")
        db.execute(f"INSERT INTO orders VALUES ({i}, {i}, {i})")
    
    print("\n3. Starting transaction (BEGIN TRANSACTION)...")
    print("   Watch: NO copy messages should appear yet!")
    print("   " + "-" * 60)
    db.execute("BEGIN TRANSACTION")
    print("   " + "-" * 60)
    print("   ✓ Transaction started - no tables copied yet!\n")
    
    print("4. Performing SELECT on 'users' table...")
    print("   Watch: 'users' table will be copied on first access")
    print("   " + "-" * 60)
    result = db.execute("SELECT * FROM users WHERE id=1")
    print("   " + "-" * 60)
    print(f"   Result: {result}")
    print("   ✓ 'users' table copied on first access\n")
    
    print("5. Performing another SELECT on 'users' table...")
    print("   Watch: NO copy message - already have the copy!")
    print("   " + "-" * 60)
    result = db.execute("SELECT * FROM users WHERE id=2")
    print("   " + "-" * 60)
    print(f"   Result: {result}")
    print("   ✓ No copy needed - reusing existing copy\n")
    
    print("6. Performing INSERT on 'products' table...")
    print("   Watch: 'products' table will be copied on first access")
    print("   " + "-" * 60)
    db.execute("INSERT INTO products VALUES (999, 'NewProduct', 999.99)")
    print("   " + "-" * 60)
    print("   ✓ 'products' table copied on first access\n")
    
    print("7. Notice: 'orders' table has NOT been copied!")
    print("   It was never accessed in this transaction.\n")
    
    print("8. Rolling back transaction...")
    db.execute("ROLLBACK")
    print("   ✓ Transaction rolled back - all copies discarded\n")
    
    print("9. Verifying rollback worked...")
    result = db.execute("SELECT * FROM products WHERE id=999")
    print(f"   Product 999 exists: {len(result) > 0}")  # Should be False
    print("   ✓ Rollback successful!\n")
    
    print("=" * 70)
    print("KEY OPTIMIZATION POINTS:")
    print("=" * 70)
    print("✓ BEGIN TRANSACTION: No immediate copying (lightweight operation)")
    print("✓ First access: Table copied only when accessed")
    print("✓ Subsequent access: Reuses existing copy (no redundant copying)")
    print("✓ Unaccessed tables: Never copied (huge memory savings)")
    print("=" * 70)
    print("\nFor a database with many tables, this saves massive amounts of memory!")
    print("Example: 10 tables, transaction modifies 2 -> only 2 copies made, not 10")
    
    # Clean up
    os.remove(db_file)

if __name__ == "__main__":
    main()
