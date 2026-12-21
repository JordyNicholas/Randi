Feature: Zero-dependency artifact importers
  Promptfoo, OpenAI Evals JSONL, and Ragas artifacts are parsed as
  static files and mapped to CaseResult JSONL that the promotion gate
  consumes without modification.

  Scenario: Promptfoo import feeds the promotion gate
    Given paired Promptfoo artifacts that improve on holdout
    When I import them as promptfoo with split holdout
    And I run the promotion gate on the imported JSONL
    Then the import succeeds
    And the imported JSONL is a valid paired dataset
    And the gate decision is APPROVE

  Scenario: OpenAI Evals JSONL import feeds the promotion gate
    Given paired OpenAI Evals JSONL artifacts that improve on holdout
    When I import them as openai-evals with split holdout
    And I run the promotion gate on the imported JSONL
    Then the import succeeds
    And the imported JSONL is a valid paired dataset
    And the gate decision is APPROVE

  Scenario: Ragas JSON import feeds the promotion gate
    Given paired Ragas JSON artifacts that improve on holdout
    When I import them as ragas json with split holdout
    And I run the promotion gate on the imported JSONL
    Then the import succeeds
    And the imported JSONL is a valid paired dataset
    And the gate decision is APPROVE

  Scenario: Ragas JSONL import feeds the promotion gate
    Given paired Ragas JSONL artifacts that improve on holdout
    When I import them as ragas jsonl with split holdout
    And I run the promotion gate on the imported JSONL
    Then the import succeeds
    And the imported JSONL is a valid paired dataset
    And the gate decision is APPROVE

  Scenario: Ragas CSV import feeds the promotion gate
    Given paired Ragas CSV artifacts that improve on holdout
    When I import them as ragas csv with split holdout
    And I run the promotion gate on the imported JSONL
    Then the import succeeds
    And the imported JSONL is a valid paired dataset
    And the gate decision is APPROVE

  Scenario: Slice field tags feed pre-declared slice evaluation
    Given paired Promptfoo artifacts with an overall gain and a lang:de regression
    When I import them as promptfoo with slice field lang
    And I run the promotion gate with pre-declared slice lang:de
    Then the import succeeds
    And the imported JSONL is a valid paired dataset
    And the gate decision is BLOCK
    And the reasons include SLICE_REGRESSION
