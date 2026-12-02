"""Built-in tools."""

from app.tools.builtin.calculator import calculator
from app.tools.builtin.computer import COMPUTER_TOOLS
from app.tools.builtin.core import BUILTIN_TOOLS
from app.tools.registry import ToolRegistry


def default_registry() -> ToolRegistry:
    reg = ToolRegistry()
    for t in [*BUILTIN_TOOLS, calculator, *COMPUTER_TOOLS]:
        reg.register(t)
    return reg
