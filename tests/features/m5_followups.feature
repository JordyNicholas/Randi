Feature: M5 cross-review follow-ups P7 P8 P9
  Framing, budget schema, and MCP startup stderr stay fail-closed.

  Scenario: An overlong JSON-RPC line does not swallow the next request
    Given a follow-up MCP server for overlong-line framing
    When the client sends an overlong line immediately followed by initialize
    Then the first MCP error code is -32700
    And the next response initializes the session
    And follow-up MCP traffic contains no holdout leaks

  Scenario: A tampered budget schema_version fails closed
    Given a SQLite budget ledger with max budget 2
    When the persisted schema_version column is set to 99
    Then reopening the budget ledger fails closed

  Scenario: Unexpected MCP startup errors do not leak relative filenames
    Given a RuntimeError that names holdout-vault.jsonl
    When randi mcp starts
    Then stderr does not contain holdout-vault.jsonl
    And stderr contains "internal error"
