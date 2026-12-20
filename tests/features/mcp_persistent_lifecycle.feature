Feature: Persistent MCP adaptive budget across server restarts
  An MCP session can exhaust the holdout query budget. Restarting the
  server against the same SQLite database must not reset remaining
  budget. Traffic never includes holdout plaintext.

  Scenario: Initialize, exhaust budget, restart, budget stays exhausted
    Given a persistent MCP budget database with max budget 1
    When the client initializes and exhausts the adaptive query budget
    Then gate_summary reports the budget is exhausted
    And MCP client traffic contains no holdout leaks
    When the MCP server restarts against the same database
    Then budget_status still reports the budget is exhausted
    And MCP client traffic contains no holdout leaks
