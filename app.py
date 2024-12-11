from coredb.database import Database

# Initialize the database with a file
db = Database('database.json')

# Example usage
db.execute("CREATE TABLE users (id int, name str, email str)")
db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")

print("Before delete:")
print(db.execute("SELECT * FROM users WHERE name='John Doe'"))
print(db.tables)

# Delete a user
db.execute("DELETE FROM users WHERE name='John Doe'")

print("After delete:")
print(db.execute("SELECT * FROM users WHERE name='John Doe'"))
print(db.tables)