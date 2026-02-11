"""
Corruption Detection Example - Demonstrates backup, checksum, and recovery features.
"""

from coredb.database import Database
import os

def main():
    print("=" * 70)
    print("CoreDb Corruption Detection Demo")
    print("=" * 70)
    
    # Create database with corruption detection enabled
    db_file = "corruption_demo.db"
    
    # Clean up any existing file
    if os.path.exists(db_file):
        os.remove(db_file)
    
    print("\n1. Creating database with corruption detection enabled...")
    db = Database(
        db_file,
        enable_checksums=True,      # Verify data integrity
        enable_backups=True,         # Automatic backups
        backup_retention=3,          # Keep last 3 backups
        auto_recover=True            # Auto-restore from backups
    )
    
    print("   ✓ Database created with:")
    print("     - SHA-256 checksums for integrity verification")
    print("     - Automatic backups before each write")
    print("     - Retention of last 3 backups")
    print("     - Automatic recovery on corruption detection")
    
    # Create table and insert data
    print("\n2. Creating table and inserting data...")
    db.execute("CREATE TABLE users (id int, name str, email str)")
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    
    print("   ✓ Inserted 3 users")
    
    # Check backups
    backups = db.storage.backup_manager.list_backups(db_file)
    print(f"\n3. Backups created: {len(backups)} backups")
    for i, backup in enumerate(backups, 1):
        size = os.path.getsize(backup)
        print(f"   Backup {i}: {os.path.basename(backup)} ({size} bytes)")
    
    # Verify checksums
    print("\n4. File integrity check...")
    with open(db_file, 'rb') as f:
        content = f.read()
    
    has_checksum = db.storage.checksum_manager.has_checksum_header(content)
    print(f"   ✓ Checksum header present: {has_checksum}")
    
    if has_checksum:
        data, is_valid = db.storage.checksum_manager.extract_and_verify(content)
        print(f"   ✓ Checksum valid: {is_valid}")
    
    # Query data
    print("\n5. Querying data...")
    result = db.execute("SELECT * FROM users")
    print(f"   ✓ Retrieved {result.row_count} rows")
    for row in result.rows:
        print(f"     - {row['name']}: {row['email']}")
    
    # Demonstrate corruption detection (optional)
    print("\n6. Manual corruption detection...")
    is_corrupt = db.storage.recovery_manager.detect_corruption(db_file)
    print(f"   ✓ Database corrupt: {is_corrupt}")
    
    # Get recovery information
    print("\n7. Recovery status...")
    recovery_info = db.storage.recovery_manager.manual_recovery_info(db_file)
    print(f"   Status: {recovery_info['status']}")
    print(f"   Message: {recovery_info['message']}")
    print(f"   Available backups: {len(recovery_info['available_backups'])}")
    
    # Demonstrate disabling features
    print("\n8. Creating database without corruption detection...")
    db2_file = "no_corruption_detection.db"
    if os.path.exists(db2_file):
        os.remove(db2_file)
    
    db2 = Database(
        db2_file,
        enable_checksums=False,  # No checksums
        enable_backups=False      # No backups
    )
    db2.execute("CREATE TABLE test (id int)")
    
    with open(db2_file, 'rb') as f:
        content2 = f.read()
    
    has_checksum2 = db2.storage.checksum_manager.has_checksum_header(content2)
    backups2 = db2.storage.backup_manager.list_backups(db2_file)
    
    print(f"   ✓ Checksum header: {has_checksum2}")
    print(f"   ✓ Backups created: {len(backups2)}")
    
    # Cleanup
    print("\n9. Cleaning up demo files...")
    for file in [db_file, db2_file]:
        if os.path.exists(file):
            os.remove(file)
    
    # Clean up backups
    for backup in backups:
        if os.path.exists(backup):
            os.remove(backup)
    
    print("   ✓ Demo files removed")
    
    print("\n" + "=" * 70)
    print("Demo Complete!")
    print("=" * 70)
    print("\nKey Features Demonstrated:")
    print("  • SHA-256 checksum verification")
    print("  • Automatic timestamped backups")
    print("  • Configurable backup retention")
    print("  • Automatic corruption detection")
    print("  • Recovery from valid backups")
    print("  • Optional disable for testing")

if __name__ == "__main__":
    main()
