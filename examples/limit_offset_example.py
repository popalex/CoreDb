"""
Example demonstrating LIMIT and OFFSET functionality in CoreDb.

This script shows various use cases:
- Basic LIMIT for restricting result size
- OFFSET for skipping rows
- Pagination using LIMIT and OFFSET together
- Combining with WHERE and ORDER BY clauses
"""

import os
import sys

# Add parent directory to path so we can import coredb
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from coredb.database import Database

def print_separator(title):
    """Print a formatted separator with title."""
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")

def main():
    # Clean up any existing database file
    db_file = 'limit_offset_demo.db'
    if os.path.exists(db_file):
        os.remove(db_file)
    
    # Initialize database
    db = Database(db_file)
    
    # Create a table with sample data
    print_separator("Setup: Creating Products Table")
    db.execute("CREATE TABLE products (id int, name str, category str, price float)")
    
    # Insert sample products
    products = [
        (1, "Laptop", "Electronics", 999.99),
        (2, "Mouse", "Electronics", 29.99),
        (3, "Keyboard", "Electronics", 79.99),
        (4, "Desk", "Furniture", 299.99),
        (5, "Chair", "Furniture", 199.99),
        (6, "Monitor", "Electronics", 349.99),
        (7, "Lamp", "Furniture", 49.99),
        (8, "Headphones", "Electronics", 149.99),
        (9, "Bookshelf", "Furniture", 129.99),
        (10, "Tablet", "Electronics", 499.99),
    ]
    
    for prod in products:
        db.execute(f"INSERT INTO products VALUES ({prod[0]}, '{prod[1]}', '{prod[2]}', {prod[3]})")
    
    print(f"Inserted {len(products)} products")
    
    # Example 1: Basic LIMIT
    print_separator("Example 1: Basic LIMIT")
    print("Query: SELECT * FROM products LIMIT 3")
    result = db.execute("SELECT * FROM products LIMIT 3")
    print(f"Results (showing first 3 products):")
    for row in result:
        print(f"  ID: {row['id']}, Name: {row['name']}, Category: {row['category']}, Price: ${row['price']}")
    
    # Example 2: Basic OFFSET
    print_separator("Example 2: Basic OFFSET")
    print("Query: SELECT * FROM products OFFSET 7")
    result = db.execute("SELECT * FROM products OFFSET 7")
    print(f"Results (skipping first 7 products):")
    for row in result:
        print(f"  ID: {row['id']}, Name: {row['name']}, Category: {row['category']}, Price: ${row['price']}")
    
    # Example 3: LIMIT and OFFSET Together (Pagination)
    print_separator("Example 3: Pagination with LIMIT and OFFSET")
    page_size = 3
    for page in range(1, 5):
        offset = (page - 1) * page_size
        print(f"\nPage {page}:")
        print(f"Query: SELECT * FROM products LIMIT {page_size} OFFSET {offset}")
        result = db.execute(f"SELECT * FROM products LIMIT {page_size} OFFSET {offset}")
        if result:
            for row in result:
                print(f"  ID: {row['id']}, Name: {row['name']}, Category: {row['category']}, Price: ${row['price']}")
        else:
            print("  (No more results)")
    
    # Example 4: LIMIT with WHERE clause
    print_separator("Example 4: LIMIT with WHERE Clause")
    print("Query: SELECT * FROM products WHERE category='Electronics' LIMIT 3")
    result = db.execute("SELECT * FROM products WHERE category='Electronics' LIMIT 3")
    print(f"Results (first 3 Electronics products):")
    for row in result:
        print(f"  ID: {row['id']}, Name: {row['name']}, Category: {row['category']}, Price: ${row['price']}")
    
    # Example 5: ORDER BY with LIMIT
    print_separator("Example 5: ORDER BY with LIMIT")
    print("Query: SELECT name, price FROM products ORDER BY price DESC LIMIT 5")
    result = db.execute("SELECT name, price FROM products ORDER BY price DESC LIMIT 5")
    print(f"Results (Top 5 most expensive products):")
    for i, row in enumerate(result, 1):
        print(f"  {i}. {row['name']}: ${row['price']}")
    
    # Example 6: WHERE, ORDER BY, LIMIT, and OFFSET
    print_separator("Example 6: Combining All Clauses")
    print("Query: SELECT name, price FROM products WHERE category='Electronics' ORDER BY price ASC LIMIT 2 OFFSET 1")
    result = db.execute("SELECT name, price FROM products WHERE category='Electronics' ORDER BY price ASC LIMIT 2 OFFSET 1")
    print(f"Results (2nd and 3rd cheapest Electronics products):")
    for row in result:
        print(f"  {row['name']}: ${row['price']}")
    
    # Example 7: LIMIT 0 (edge case)
    print_separator("Example 7: Edge Case - LIMIT 0")
    print("Query: SELECT * FROM products LIMIT 0")
    result = db.execute("SELECT * FROM products LIMIT 0")
    print(f"Results: {result} (empty as expected)")
    
    # Example 8: OFFSET larger than row count
    print_separator("Example 8: Edge Case - OFFSET Beyond Row Count")
    print("Query: SELECT * FROM products OFFSET 100")
    result = db.execute("SELECT * FROM products OFFSET 100")
    print(f"Results: {result} (empty as expected)")
    
    print_separator("Demo Complete")
    print("\nKey Takeaways:")
    print("  • LIMIT restricts the number of rows returned")
    print("  • OFFSET skips a specified number of rows")
    print("  • Together they enable efficient pagination")
    print("  • Works seamlessly with WHERE and ORDER BY clauses")
    print("  • Essential for working with large datasets")
    
    # Clean up
    os.remove(db_file)

if __name__ == "__main__":
    main()
