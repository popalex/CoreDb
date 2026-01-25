"""
Example demonstrating ORDER BY functionality in CoreDb.
"""
from coredb.database import Database
import os

# Clean up any existing database
if os.path.exists('order_by_demo.db'):
    os.remove('order_by_demo.db')

# Initialize the database
db = Database('order_by_demo.db')

# Create a products table
db.execute("CREATE TABLE products (id int, name str, price int, stock int)")

# Insert some sample data
print("Inserting sample products...")
db.execute("INSERT INTO products VALUES (3, 'Laptop', 1200, 5)")
db.execute("INSERT INTO products VALUES (1, 'Mouse', 25, 50)")
db.execute("INSERT INTO products VALUES (5, 'Keyboard', 75, 30)")
db.execute("INSERT INTO products VALUES (2, 'Monitor', 300, 15)")
db.execute("INSERT INTO products VALUES (4, 'Webcam', 80, 20)")

print("\n" + "="*60)
print("ORDER BY Examples")
print("="*60)

# Example 1: ORDER BY id ASC (default)
print("\n1. SELECT * FROM products ORDER BY id")
result = db.execute("SELECT * FROM products ORDER BY id")
for row in result:
    print(f"   ID: {row['id']}, Name: {row['name']}, Price: ${row['price']}, Stock: {row['stock']}")

# Example 2: ORDER BY price DESC
print("\n2. SELECT * FROM products ORDER BY price DESC")
result = db.execute("SELECT * FROM products ORDER BY price DESC")
for row in result:
    print(f"   ID: {row['id']}, Name: {row['name']}, Price: ${row['price']}, Stock: {row['stock']}")

# Example 3: ORDER BY name ASC
print("\n3. SELECT * FROM products ORDER BY name ASC")
result = db.execute("SELECT * FROM products ORDER BY name ASC")
for row in result:
    print(f"   ID: {row['id']}, Name: {row['name']}, Price: ${row['price']}, Stock: {row['stock']}")

# Example 4: ORDER BY with WHERE clause
print("\n4. SELECT * FROM products WHERE id=1 ORDER BY name ASC")
result = db.execute("SELECT * FROM products WHERE id=1 ORDER BY name ASC")
for row in result:
    print(f"   ID: {row['id']}, Name: {row['name']}, Price: ${row['price']}, Stock: {row['stock']}")

# Example 5: ORDER BY specific columns
print("\n5. SELECT name, price FROM products ORDER BY price ASC")
result = db.execute("SELECT name, price FROM products ORDER BY price ASC")
for row in result:
    print(f"   Name: {row['name']}, Price: ${row['price']}")

# Example 6: Testing NULL handling
print("\n" + "="*60)
print("Testing NULL values in ORDER BY")
print("="*60)
db.execute("CREATE TABLE customers (id int, name str, email str)")
db.execute("INSERT INTO customers VALUES (1, 'Alice', 'alice@example.com')")
db.execute("INSERT INTO customers VALUES (2, 'Bob', NULL)")
db.execute("INSERT INTO customers VALUES (3, 'Charlie', 'charlie@example.com')")
db.execute("INSERT INTO customers VALUES (4, 'David', NULL)")

print("\n6. SELECT * FROM customers ORDER BY email ASC")
print("   (Note: NULL values appear first)")
result = db.execute("SELECT * FROM customers ORDER BY email ASC")
for row in result:
    print(f"   ID: {row['id']}, Name: {row['name']}, Email: {row['email']}")

print("\n7. SELECT * FROM customers ORDER BY email DESC")
print("   (Note: NULL values still appear first)")
result = db.execute("SELECT * FROM customers ORDER BY email DESC")
for row in result:
    print(f"   ID: {row['id']}, Name: {row['name']}, Email: {row['email']}")

print("\n" + "="*60)
print("ORDER BY demonstration complete!")
print("="*60)

# Cleanup
os.remove('order_by_demo.db')
