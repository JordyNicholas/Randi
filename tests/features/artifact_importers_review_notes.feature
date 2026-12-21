Feature: PR #17 review-note follow-ups (N1–N7)
  Fail-closed JSON constants, CSV/JSONL edge cases, Ragas slice-field
  exclusion, OpenAI Evals merge conflicts, and pairing slice parity.

  Scenario Outline: Non-RFC 8259 JSON constants are rejected
    Given a <kind> artifact containing a literal <constant>
    When I import that single artifact as <kind>
    Then the import fails
    And the error does not contain artifact secrets
    And the error does not contain the JSON constant <constant>

    Examples:
      | kind         | constant  |
      | promptfoo    | NaN       |
      | promptfoo    | Infinity  |
      | promptfoo    | -Infinity |
      | openai-evals | NaN       |
      | ragas-json   | Infinity  |
      | ragas-jsonl  | -Infinity |

  Scenario: Duplicate CSV headers are rejected
    Given a ragas-csv artifact with duplicate column headers
    When I import that single artifact as ragas-csv
    Then the import fails
    And the error mentions duplicate

  Scenario: CSV with more than 256 columns is rejected
    Given a ragas-csv artifact with 257 columns
    When I import that single artifact as ragas-csv
    Then the import fails

  Scenario: Ragged CSV rows are rejected
    Given a ragas-csv artifact with a ragged row
    When I import that single artifact as ragas-csv
    Then the import fails

  Scenario: Truncated JSONL is rejected
    Given an openai-evals artifact with a truncated JSONL line
    When I import that single artifact as openai-evals
    Then the import fails

  Scenario: Non-object JSONL is rejected
    Given an openai-evals artifact with a non-object JSONL line
    When I import that single artifact as openai-evals
    Then the import fails

  Scenario: Pairing rejects slice mismatch
    Given paired Promptfoo artifacts whose slice values disagree
    When I import them as promptfoo with slice field lang
    Then the import fails

  Scenario: Ragas numeric slice-field is not ingested as a metric
    Given a Ragas JSON artifact with a numeric-looking custom slice field
    When I import that single artifact as ragas-json with slice field tier
    Then the single-artifact import succeeds
    And the imported case does not treat the slice field as a metric

  Scenario: OpenAI Evals duplicate metrics events are rejected
    Given an openai-evals artifact with duplicate metrics events
    When I import that single artifact as openai-evals
    Then the import fails
    And the error mentions duplicate

  Scenario: OpenAI Evals conflicting slices are rejected
    Given an openai-evals artifact with conflicting slices
    When I import that single artifact as openai-evals with slice field lang
    Then the import fails
