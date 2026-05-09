"""Terminal color utilities for agent output differentiation."""

class Colors:
    """ANSI color codes for terminal output."""
    # Reset
    RESET = '\033[0m'
    BOLD = '\033[1m'
    DIM = '\033[2m'

    # Agent colors
    INGESTION = '\033[94m'    # Blue
    ROOT_CAUSE = '\033[95m'   # Magenta/Purple
    EXECUTOR = '\033[92m'     # Green
    REFLECTION = '\033[93m'   # Yellow

    # Status colors
    SUCCESS = '\033[92m'      # Green
    WARNING = '\033[93m'      # Yellow
    ERROR = '\033[91m'        # Red
    INFO = '\033[96m'         # Cyan

    # Tool colors
    TOOL_CALL = '\033[96m'    # Cyan
    TOOL_RESULT = '\033[90m'  # Gray

    # Final report - bright white on green background
    FINAL_REPORT = '\033[97;42m'  # Bright white text, green background


def colored(text: str, color: str) -> str:
    """Wrap text with color codes."""
    return f"{color}{text}{Colors.RESET}"


def agent_print(agent: str, message: str, style: str = "normal"):
    """Print with agent-specific color prefix.

    Args:
        agent: One of 'ingestion', 'root_cause', 'executor', 'reflection'
        message: Message to print
        style: 'normal', 'header', 'success', 'warning', 'error'
    """
    color_map = {
        'ingestion': Colors.INGESTION,
        'root_cause': Colors.ROOT_CAUSE,
        'executor': Colors.EXECUTOR,
        'reflection': Colors.REFLECTION,
    }

    prefix_map = {
        'ingestion': '[ingestion]',
        'root_cause': '[root_cause]',
        'executor': '[executor]',
        'reflection': '[reflection]',
    }

    color = color_map.get(agent, Colors.RESET)
    prefix = prefix_map.get(agent, f'[{agent}]')

    if style == "header":
        print(f"{color}{Colors.BOLD}{'='*80}")
        print(f"{prefix} {message}")
        print(f"{'='*80}{Colors.RESET}")
    elif style == "success":
        print(f"{color}{prefix} OK {message}{Colors.RESET}")
    elif style == "warning":
        print(f"{Colors.WARNING}{prefix} WARN {message}{Colors.RESET}")
    elif style == "error":
        print(f"{Colors.ERROR}{prefix} ERROR {message}{Colors.RESET}")
    else:
        print(f"{color}{prefix} {message}{Colors.RESET}")
