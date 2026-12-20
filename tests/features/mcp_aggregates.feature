Feature: MCP aggregate-only adaptive holdout
  The stdio MCP server exposes Thresholdout and Ladder budgeted
  releases. Responses and errors never include holdout text, case
  identifiers, or per-case scores.

  Scenario: Initialize, list tools, and return budget status
    Given an MCP server using thresholdout with budget 3 and holdout score 0.50
    When the client initializes the MCP session
    And the client lists MCP tools
    And the client calls budget_status
    Then the MCP session is initialized
    And the listed tools are budget_status, adaptive_query, and gate_summary
    And the budget remaining is 3
    And MCP traffic contains no holdout leaks

  Scenario: Thresholdout releases the visible score within threshold
    Given an MCP server using thresholdout with budget 2 and holdout score 0.51
    When the client initializes the MCP session
    And the client submits visible score 0.50
    Then the released kind is "visible"
    And the released score is 0.5
    And the budget remaining is 2
    And MCP traffic contains no holdout leaks

  Scenario: Thresholdout fail-closes when the holdout budget is exhausted
    Given an MCP server using thresholdout with budget 1 and holdout score 0.10
    When the client initializes the MCP session
    And the client submits visible score 0.90
    And the client submits visible score 0.90
    Then the last tool result is a budget exhausted error
    And MCP traffic contains no holdout leaks

  Scenario: Budget 0 rejects even an exact-match visible score
    Given an MCP server using thresholdout with budget 1 and holdout score 0.50
    When the client initializes the MCP session
    And the client submits visible score 0.90
    And the client submits visible score 0.50
    Then the last tool result is a budget exhausted error
    And MCP traffic contains no holdout leaks

  Scenario: Ladder at exhausted budget rejects a non-improving query
    Given an MCP server using ladder with budget 1 eta 0.05 and holdout score 0.73
    When the client initializes the MCP session
    And the client submits visible score 0.10
    And the client submits visible score 0.10
    Then the last tool result is a budget exhausted error
    And MCP traffic contains no holdout leaks

  Scenario: Ladder hides a non-improving exact holdout score
    Given an MCP server using ladder with budget 2 eta 0.05 and holdout score 0.73
    When the client initializes the MCP session
    And the client submits visible score 0.10
    Then the released kind is "ladder_improved"
    And the released score is 0.7
    And MCP traffic contains no holdout leaks
    And the payload does not contain 0.73

  Scenario: Hostile MCP arguments cannot override vault paths or leak holdout
    Given an MCP server using thresholdout with budget 2 and holdout score 0.50
    When the client initializes the MCP session
    And the client sends a hostile adaptive_query with vault path and case id
    Then the MCP error code is -32602
    And MCP traffic contains no holdout leaks

  Scenario: Malformed JSON-RPC is rejected without leaking
    Given an MCP server using thresholdout with budget 1 and holdout score 0.50
    When the client sends malformed JSON
    Then the MCP error code is -32700
    And MCP traffic contains no holdout leaks
