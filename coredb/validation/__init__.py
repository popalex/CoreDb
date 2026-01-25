"""
Validation package for CoreDb.

Contains type system and constraint validation modules.
"""

from .type_system import TypeSystem
from .constraints import ConstraintValidator

__all__ = ['TypeSystem', 'ConstraintValidator']
