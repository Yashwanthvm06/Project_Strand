"""End-to-end integration test entrypoint for Strand DNA (delegates to modular suites under tests/)."""

from tests.test_core_continuity import test_strand_end_to_end
from tests.test_mcp_and_wire import test_mcp_server_tools, test_mcp_stdio_wire_protocol
from tests.test_regressions_v1 import test_review_regressions
from tests.test_security_and_gates import test_v1_2_security_and_category_gates


if __name__ == "__main__":
    test_strand_end_to_end()
    test_review_regressions()
    test_mcp_server_tools()
    test_mcp_stdio_wire_protocol()
    test_v1_2_security_and_category_gates()
