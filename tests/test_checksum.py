"""
Tests for ChecksumManager - SHA-256 checksum generation and verification.
"""

import pytest
from coredb.storage.checksum_manager import ChecksumManager, HEADER, HEADER_SIZE, CHECKSUM_SIZE


class TestChecksumManager:
    """Test ChecksumManager functionality."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.manager = ChecksumManager()
    
    def test_calculate_checksum_empty_data(self):
        """Test checksum calculation for empty data."""
        data = b""
        checksum = self.manager.calculate_checksum(data)
        
        # SHA-256 of empty string is known constant
        expected = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        assert checksum == expected
        assert len(checksum) == 64  # Hex string of 32 bytes
    
    def test_calculate_checksum_consistent(self):
        """Test checksum calculation is deterministic."""
        data = b"Hello, World!"
        
        checksum1 = self.manager.calculate_checksum(data)
        checksum2 = self.manager.calculate_checksum(data)
        
        assert checksum1 == checksum2
        assert len(checksum1) == 64
    
    def test_calculate_checksum_different_data(self):
        """Test different data produces different checksums."""
        data1 = b"Hello, World!"
        data2 = b"Hello, World?"  # One character different
        
        checksum1 = self.manager.calculate_checksum(data1)
        checksum2 = self.manager.calculate_checksum(data2)
        
        assert checksum1 != checksum2
    
    def test_calculate_checksum_large_data(self):
        """Test checksum calculation for large data."""
        data = b"x" * 1_000_000  # 1MB of data
        
        checksum = self.manager.calculate_checksum(data)
        
        assert len(checksum) == 64
        assert checksum.isalnum()  # Hex string
    
    def test_verify_checksum_valid(self):
        """Test verification of valid checksum."""
        data = b"Test data"
        expected = self.manager.calculate_checksum(data)
        
        is_valid = self.manager.verify_checksum(data, expected)
        
        assert is_valid is True
    
    def test_verify_checksum_invalid(self):
        """Test verification of invalid checksum."""
        data = b"Test data"
        wrong_checksum = "0" * 64
        
        is_valid = self.manager.verify_checksum(data, wrong_checksum)
        
        assert is_valid is False
    
    def test_verify_checksum_tampered_data(self):
        """Test verification detects tampered data."""
        original_data = b"Original data"
        tampered_data = b"Tampered data"
        
        original_checksum = self.manager.calculate_checksum(original_data)
        
        # Verify tampered data with original checksum
        is_valid = self.manager.verify_checksum(tampered_data, original_checksum)
        
        assert is_valid is False
    
    def test_add_checksum_header(self):
        """Test adding checksum header to data."""
        data = b"Test MessagePack data"
        
        result = self.manager.add_checksum_header(data)
        
        # Check header present
        assert result[:HEADER_SIZE] == HEADER
        
        # Check total length
        assert len(result) == HEADER_SIZE + CHECKSUM_SIZE + len(data)
        
        # Verify checksum is hex string
        checksum_bytes = result[HEADER_SIZE:HEADER_SIZE + CHECKSUM_SIZE]
        checksum_str = checksum_bytes.decode('ascii')
        assert len(checksum_str) == 64
        assert all(c in '0123456789abcdef' for c in checksum_str)
    
    def test_add_checksum_header_empty_data(self):
        """Test adding checksum header to empty data."""
        data = b""
        
        result = self.manager.add_checksum_header(data)
        
        assert result[:HEADER_SIZE] == HEADER
        assert len(result) == HEADER_SIZE + CHECKSUM_SIZE
    
    def test_has_checksum_header_valid(self):
        """Test detection of valid checksum header."""
        data = b"Test data"
        file_content = self.manager.add_checksum_header(data)
        
        has_header = self.manager.has_checksum_header(file_content)
        
        assert has_header is True
    
    def test_has_checksum_header_missing(self):
        """Test detection of missing checksum header."""
        file_content = b"Raw data without header"
        
        has_header = self.manager.has_checksum_header(file_content)
        
        assert has_header is False
    
    def test_has_checksum_header_too_short(self):
        """Test detection fails on file too short."""
        file_content = b"Short"
        
        has_header = self.manager.has_checksum_header(file_content)
        
        assert has_header is False
    
    def test_has_checksum_header_wrong_header(self):
        """Test detection of wrong header."""
        wrong_header = b"WRONG_HEADER_WRONG_HEADER_WRONG_"  # 32 bytes
        file_content = wrong_header + b"x" * 100
        
        has_header = self.manager.has_checksum_header(file_content)
        
        assert has_header is False
    
    def test_extract_and_verify_valid(self):
        """Test extraction and verification of valid data."""
        original_data = b"MessagePack serialized data"
        file_content = self.manager.add_checksum_header(original_data)
        
        extracted_data, is_valid = self.manager.extract_and_verify(file_content)
        
        assert extracted_data == original_data
        assert is_valid is True
    
    def test_extract_and_verify_corrupted(self):
        """Test extraction detects corrupted data."""
        original_data = b"Original data"
        file_content = self.manager.add_checksum_header(original_data)
        
        # Corrupt the data part (after header and checksum)
        corrupted = bytearray(file_content)
        corrupted[HEADER_SIZE + CHECKSUM_SIZE] ^= 0xFF  # Flip bits
        corrupted = bytes(corrupted)
        
        extracted_data, is_valid = self.manager.extract_and_verify(corrupted)
        
        # Data is extracted but marked invalid
        assert extracted_data != original_data
        assert is_valid is False
    
    def test_extract_and_verify_tampered_checksum(self):
        """Test detection of tampered checksum."""
        original_data = b"Test data"
        file_content = self.manager.add_checksum_header(original_data)
        
        # Tamper with checksum
        tampered = bytearray(file_content)
        tampered[HEADER_SIZE] = ord('X')  # Change first checksum character
        tampered = bytes(tampered)
        
        extracted_data, is_valid = self.manager.extract_and_verify(tampered)
        
        assert extracted_data == original_data  # Data itself is correct
        assert is_valid is False  # But checksum doesn't match
    
    def test_extract_and_verify_file_too_short(self):
        """Test extraction fails on file too short."""
        file_content = b"Too short"
        
        with pytest.raises(ValueError, match="File too short"):
            self.manager.extract_and_verify(file_content)
    
    def test_extract_and_verify_invalid_header(self):
        """Test extraction fails on invalid header."""
        wrong_header = b"WRONG_HEADER_WRONG_HEADER_WRONG_"
        checksum = b"x" * 64
        data = b"Some data"
        file_content = wrong_header + checksum + data
        
        with pytest.raises(ValueError, match="Invalid header"):
            self.manager.extract_and_verify(file_content)
    
    def test_roundtrip_add_and_extract(self):
        """Test full roundtrip: add header then extract."""
        original_data = b"Test roundtrip data with some length"
        
        # Add header
        file_content = self.manager.add_checksum_header(original_data)
        
        # Extract and verify
        extracted_data, is_valid = self.manager.extract_and_verify(file_content)
        
        assert extracted_data == original_data
        assert is_valid is True
    
    def test_roundtrip_large_data(self):
        """Test roundtrip with large data."""
        original_data = b"x" * 1_000_000  # 1MB
        
        file_content = self.manager.add_checksum_header(original_data)
        extracted_data, is_valid = self.manager.extract_and_verify(file_content)
        
        assert extracted_data == original_data
        assert is_valid is True
    
    def test_roundtrip_binary_data(self):
        """Test roundtrip with binary data (non-printable)."""
        original_data = bytes(range(256))  # All byte values
        
        file_content = self.manager.add_checksum_header(original_data)
        extracted_data, is_valid = self.manager.extract_and_verify(file_content)
        
        assert extracted_data == original_data
        assert is_valid is True
    
    def test_multiple_checksums_independent(self):
        """Test multiple data items have independent checksums."""
        data1 = b"First data"
        data2 = b"Second data"
        
        content1 = self.manager.add_checksum_header(data1)
        content2 = self.manager.add_checksum_header(data2)
        
        # Extract checksums
        checksum1 = content1[HEADER_SIZE:HEADER_SIZE + CHECKSUM_SIZE]
        checksum2 = content2[HEADER_SIZE:HEADER_SIZE + CHECKSUM_SIZE]
        
        assert checksum1 != checksum2
        
        # Verify both independently
        extracted1, valid1 = self.manager.extract_and_verify(content1)
        extracted2, valid2 = self.manager.extract_and_verify(content2)
        
        assert extracted1 == data1
        assert extracted2 == data2
        assert valid1 is True
        assert valid2 is True
