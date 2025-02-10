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

- [X] Primary Keys: Implement support Primary Keys

- [X] Transactions: Add support for transactions to ensure atomicity, consistency, isolation, and durability (ACID properties). (just basic support)

- [X] Joins: Support SQL joins (INNER JOIN, LEFT JOIN, etc.) to allow querying across multiple tables.

- [ ] Constraints: Implement constraints such as foreign keys, unique constraints, and not-null constraints.
    - [X] NOT NULL
    - [ ] FK
    - [ ] Unique

- [ ] Aggregate Functions: Add support for aggregate functions like COUNT, SUM, AVG, MIN, and MAX.

- [ ] Order By: Implement the ORDER BY clause to allow sorting of query results.

- [ ] Group By: Add support for the GROUP BY clause to group rows that have the same values in specified columns.

- [ ] Limit and Offset: Implement LIMIT and OFFSET clauses to control the number of rows returned by a query.

## Improvements:

- [ ] Hybrid Storage Models: Support both row-based and columnar storage for different types of workloads, allowing users to optimize for transactional or analytical queries as needed.

- [ ] Versioning and Temporal Data: Implement built-in support for versioning of data and temporal queries, allowing users to easily track changes over time and query historical states of the data.

- [ ] Advanced Security Features: Integrate features such as role-based access control, data encryption at rest and in transit, and advanced auditing capabilities to enhance data security.
  
- [ ] Integrated Machine Learning: Provide built-in machine learning capabilities that allow users to run predictive analytics directly within the database using SQL-like syntax.

- [ ] Custom Data Types: Allow users to define custom data types and functions, enhancing flexibility and enabling the database to handle more specialized use cases.

- [ ] Native JSON/XML Support: Offer advanced support for JSON and XML data types with powerful querying capabilities, including indexing and manipulation functions.

- [ ] Real-time Analytics: Implement features that enable real-time data processing and analytics, such as streaming data ingestion and immediate query results.

- [ ] Dynamic Indexing: Allow for automatic or dynamic indexing based on query patterns and usage metrics, optimizing performance without manual intervention.

- [ ] Multi-Model Capabilities: Support multiple data models (e.g., relational, graph, document) within the same database, enabling users to choose the best model for their specific use cases.

- [ ] User-Friendly Query Interface: Develop a more intuitive query language or a visual query builder that simplifies complex queries for users who may not be SQL experts.

- [ ] Built-in Data Governance: Provide tools for data lineage, quality checks, and compliance tracking, making it easier for organizations to manage their data governance needs.

- [ ] Extensible Plugins: Create a plugin architecture that allows third-party developers to extend the database's capabilities with custom functions, connectors, and tools.

- [ ] Comprehensive Monitoring and Analytics: Integrate advanced monitoring tools that provide insights into performance, query optimization, and system health, with actionable recommendations.

- [ ] Multi-Tenancy Support: Design the database to handle multiple tenants with strong isolation and security features, making it ideal for SaaS applications.

- [ ] Geospatial Capabilities: If applicable, enhance support for geospatial data types and queries, enabling spatial analysis and location-based services.

- [ ] Enhanced Caching Mechanisms: Implement intelligent caching strategies that improve read performance and reduce load on the database.

- [ ] Seamless Cloud Integration: Create features that facilitate easy migration to and from cloud environments, including support for hybrid cloud architectures.

- [ ] Collaborative Features: Introduce features that allow multiple users to collaborate on database queries or data management tasks in real-time.

- [ ] Automated Maintenance: Implement self-tuning capabilities that automatically optimize performance and manage resources based on usage patterns.

- [ ] Community-driven Development: Foster an open-source community around your database, encouraging user contributions and feedback to drive feature development.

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
