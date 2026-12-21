Feature: Loopback MCP Streamable HTTP
  `randi mcp --transport http` serves the same aggregate-only oracle
  as stdio on loopback, fail-closed against DNS rebinding and CSRF.

  Scenario: Initialize, list tools, and call the aggregate oracle
    Given a loopback MCP HTTP server with budget 2
    When the HTTP client initializes the MCP session
    And the HTTP client lists MCP tools
    And the HTTP client calls budget_status
    Then the HTTP status is 200
    And the listed HTTP tools are budget_status, adaptive_query, and gate_summary
    And the HTTP budget remaining is 2
    And HTTP traffic contains no holdout leaks
    And no MCP session header is present

  Scenario: GET and DELETE are method not allowed
    Given a loopback MCP HTTP server with budget 1
    When the HTTP client sends GET to /mcp
    Then the HTTP status is 405
    When the HTTP client sends DELETE to /mcp
    Then the HTTP status is 405

  Scenario: Bad Host is forbidden
    Given a loopback MCP HTTP server with budget 1
    When the HTTP client posts with Host evil.com
    Then the HTTP status is 403
    And HTTP traffic contains no holdout leaks

  Scenario: Disallowed Origin is forbidden and allowed Origin succeeds
    Given a loopback MCP HTTP server with budget 1 and allowed origin http://127.0.0.1:3000
    When the HTTP client posts with Origin http://evil.example
    Then the HTTP status is 403
    When the HTTP client initializes with Origin http://127.0.0.1:3000
    Then the HTTP status is 200

  Scenario: Wrong Content-Type and oversized payload fail closed
    Given a loopback MCP HTTP server with budget 1
    When the HTTP client posts with Content-Type text/plain
    Then the HTTP status is 415
    When the HTTP client posts an oversized Content-Length
    Then the HTTP status is 413

  Scenario: Non-loopback host is rejected at startup
    When I start randi mcp HTTP bound to 0.0.0.0
    Then the MCP HTTP exit code is 2
    And the error mentions loopback
    And the MCP HTTP error does not contain a traceback

  Scenario: Concurrent HTTP queries cannot overspend the budget
    Given a loopback MCP HTTP server with budget 1
    When the HTTP client initializes the MCP session
    And eight HTTP clients submit consuming adaptive queries
    Then exactly one HTTP query consumed budget
    And the HTTP budget remaining is 0
    And HTTP traffic contains no holdout leaks

  Scenario: Keep-alive Origin reject does not smuggle a second request
    Given a loopback MCP HTTP server with budget 1
    When the HTTP client initializes the MCP session
    And a keep-alive POST with disallowed Origin smuggles adaptive_query
    Then the HTTP status is 403
    And the connection is closed
    When the HTTP client calls budget_status
    Then the HTTP budget remaining is 1
    And HTTP traffic contains no holdout leaks

  Scenario: Duplicate Content-Type is rejected
    Given a loopback MCP HTTP server with budget 1
    When the HTTP client posts with duplicate Content-Type application/json and text/plain
    Then the HTTP status is 400
    And the connection is closed

  Scenario: Connection limit saturation returns 503 then recovers
    Given a loopback MCP HTTP server with budget 1 and max connections 2
    When two HTTP connections are held open
    And the HTTP client initializes the MCP session
    Then the HTTP status is 503
    And the connection is closed
    When the held HTTP connections are released
    And the HTTP client initializes the MCP session
    Then the HTTP status is 200
