"""
ChecksumManager - Handles SHA-256 checksum generation and verification.

This module provides checksum-based integrity verification for database files.
"""

import hashlib
import logging
from typing import Tuple

logger = logging.getLogger(__name__)

# File format constants
HEADER = b"COREDB_V1_MSGPACK_CHKSUM_SHA256_"  # Exactly 32 bytes (padded)
HEADER_SIZE = 32  # bytes
CHECKSUM_SIZE = 64  # bytes (hex string)
TOTAL_HEADER_SIZE = HEADER_SIZE + CHECKSUM_SIZE  # 96 bytes


class ChecksumManager:
    """Manages checksum generation and verification for database files."""
    
    def __init__(self):
        """Initialize ChecksumManager."""
        pass
    
    def calculate_checksum(self, data: bytes) -> str:
        """
        Calculate SHA-256 checksum for data.
        
        Args:
            data: Binary data to checksum
            
        Returns:
            Hexadecimal checksum string (64 characters)
        """
        hash_obj = hashlib.sha256(data)
        return hash_obj.hexdigest()
    
    def verify_checksum(self, data: bytes, expected: str) -> bool:
        """
        Verify data against expected checksum.
        
        Args:
            data: Binary data to verify
            expected: Expected checksum (hex string)
            
        Returns:
            True if checksum matches, False otherwise
        """
        actual = self.calculate_checksum(data)
        return actual == expected
    
    def add_checksum_header(self, data: bytes) -> bytes:
        """
        Add checksum header to data.
        
        Format: [HEADER: 32 bytes][CHECKSUM: 64 bytes hex][DATA: variable]
        
        Args:
            data: MessagePack serialized data
            
        Returns:
            Data with checksum header prepended
        """
        checksum = self.calculate_checksum(data)
        checksum_bytes = checksum.encode('ascii')
        
        return HEADER + checksum_bytes + data
    
    def has_checksum_header(self, file_content: bytes) -> bool:
        """
        Check if file content has checksum header.
        
        Args:
            file_content: Raw file content
            
        Returns:
            True if header is present, False otherwise
        """
        if len(file_content) < TOTAL_HEADER_SIZE:
            return False
        
        return file_content[:HEADER_SIZE] == HEADER
    
    def extract_and_verify(self, file_content: bytes) -> Tuple[bytes, bool]:
        """
        Extract data and verify checksum.
        
        Args:
            file_content: Raw file content with checksum header
            
        Returns:
            Tuple of (data, is_valid):
                - data: Extracted MessagePack data (without header)
                - is_valid: True if checksum is valid, False otherwise
                
        Raises:
            ValueError: If file content is too short or header is missing
        """
        if len(file_content) < TOTAL_HEADER_SIZE:
            raise ValueError(
                f"File too short: expected at least {TOTAL_HEADER_SIZE} bytes, "
                f"got {len(file_content)}"
            )
        
        # Extract header
        header = file_content[:HEADER_SIZE]
        if header != HEADER:
            raise ValueError(
                f"Invalid header: expected {HEADER!r}, got {header!r}"
            )
        
        # Extract checksum
        checksum_bytes = file_content[HEADER_SIZE:TOTAL_HEADER_SIZE]
        expected_checksum = checksum_bytes.decode('ascii')
        
        # Extract data
        data = file_content[TOTAL_HEADER_SIZE:]
        
        # Verify checksum
        is_valid = self.verify_checksum(data, expected_checksum)
        
        if is_valid:
            logger.debug(f"Checksum verification passed: {expected_checksum}")
        else:
            actual_checksum = self.calculate_checksum(data)
            logger.warning(
                f"Checksum verification failed! "
                f"Expected: {expected_checksum}, Actual: {actual_checksum}"
            )
        
        return data, is_valid
