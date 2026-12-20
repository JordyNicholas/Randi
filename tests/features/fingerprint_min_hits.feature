Feature: Invalid vault fingerprint min_hits fail closed
  CLI and JSON load reject out-of-range or non-integer min_hits.
  Errors never include holdout plaintext, HMAC digests, or tracebacks.

  Scenario Outline: CLI rejects invalid min_hits
    Given a synthetic fingerprint source JSONL
    When the operator runs randi fingerprint with min-hits "<value>"
    Then the fingerprint command exits 2
    And fingerprint CLI output contains no traceback
    And fingerprint CLI output contains no holdout plaintext

    Examples:
      | value |
      | 0     |
      | -1    |
      | 33    |
      | abc   |
      | 1.5   |
      | true  |

  Scenario Outline: JSON load rejects invalid min_hits
    When vault fingerprints JSON is loaded with min_hits <raw>
    Then fingerprints JSON load fails closed
    And the JSON load error contains no holdout plaintext

    Examples:
      | raw |
      | 0   |
      | -1  |
      | 33  |
      | 1.5 |
      | "abc" |
      | "5" |
      | 5.0 |
      | true |
      | false |
